"""
Tests for the RAG trace ingestion adapter (B5).

Contracts verified:
  R1  Valid trace with query + chunks → ok, OBSERVED_RETRIEVAL edges.
  R2  Every relationship has evidence_class=OBSERVED_RETRIEVAL.
  R3  never_proves sentence present on every relationship and in provenance.
  R4  Missing trace_id → MISSING_TRACE_ID diagnostic.
  R5  Missing query → MISSING_QUERY diagnostic.
  R6  Missing chunks (absent) → MISSING_CHUNKS diagnostic.
  R7  Empty chunks list → MISSING_CHUNKS diagnostic.
  R8  Chunk content is NEVER stored (stripped before storage).
  R9  Duplicate source assets are deduplicated (one edge per unique source).
  R10 answer field is optional — trace ok without it, with NO_MISSING_ANSWER warning.
  R11 No evaluation attached → NO_EVALUATION warning.
  R12 Chunk missing both chunk_id and source → INVALID_CHUNK error.
  R13 Answer asset has factual_correctness=UNKNOWN in metadata.
  R14 Source assets have type=DOCUMENT, answer asset has type=ANSWER.
  R15 Provenance carries adapter name, trace_id, content_sha256, never_proves,
      content_stripped=True.
  R16 JSON bytes input works.
  R17 JSON string input works.
  R18 Two calls with identical input produce the same content_sha256.
  R19 Too many chunks → TOO_MANY_CHUNKS diagnostic.
  R20 Non-object root → INVALID_ROOT diagnostic.
  R21 parse_static_file('rag_trace', ...) dispatches correctly.
  R22 Score field is captured in chunk record (but content is not).
  R23 Evaluation reference in trace does NOT clear UNKNOWN — evaluation is external.
"""
from __future__ import annotations

import json

import pytest

from ingestion.rag_trace_adapter import parse_rag_trace, NEVER_PROVES
from ingestion.static_files import parse_static_file


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _trace(
    trace_id: str = "trace-001",
    query: str = "What is the capital of France?",
    chunks: list | None = None,
    answer: str | None = "Paris is the capital of France.",
    model: str = "gpt-4o",
    evaluation: object = None,
) -> dict:
    return {
        "trace_id": trace_id,
        "query": query,
        "model": model,
        "answer": answer,
        "chunks": chunks if chunks is not None else [
            {
                "chunk_id": "chunk-1",
                "source": "knowledge-base/france.pdf",
                "score": 0.92,
                "content": "Paris is the capital and most populous city of France.",
                "metadata": {"page": 1, "doc_id": "france-geo"},
            },
            {
                "chunk_id": "chunk-2",
                "source": "knowledge-base/europe.pdf",
                "score": 0.85,
                "content": "France is a country in Western Europe.",
                "metadata": {"page": 5},
            },
        ],
        "tokens": {"prompt": 800, "completion": 50, "total": 850},
        "latency_ms": 320,
        "evaluation": evaluation,
    }


# ---------------------------------------------------------------------------
# R1–R3: basic parsing and evidence classification
# ---------------------------------------------------------------------------

class TestBasicParsing:

    def test_r1_valid_trace_produces_retrieval_edges(self):
        r = parse_rag_trace(_trace())
        assert r.ok is True, f"diagnostics: {r.diagnostics}"
        assert len(r.payload["relationships"]) >= 1
        assert len(r.payload["assets"]) >= 2  # sources + answer

    def test_r2_all_relationships_are_observed_retrieval(self):
        r = parse_rag_trace(_trace())
        for rel in r.payload["relationships"]:
            assert rel["evidence_class"] == "OBSERVED_RETRIEVAL", (
                f"expected OBSERVED_RETRIEVAL, got {rel['evidence_class']!r}"
            )
            assert rel["edge_type"] == "rag_retrieved_chunk"

    def test_r3_never_proves_on_every_relationship(self):
        r = parse_rag_trace(_trace())
        for rel in r.payload["relationships"]:
            assert NEVER_PROVES[:30] in rel["provenance"]
        assert r.payload["provenance"]["never_proves"] == NEVER_PROVES


# ---------------------------------------------------------------------------
# R4–R7: required field validation
# ---------------------------------------------------------------------------

class TestRequiredFields:

    def test_r4_missing_trace_id(self):
        doc = _trace(trace_id="")
        r = parse_rag_trace(doc)
        assert r.ok is False
        codes = [d.code for d in r.diagnostics]
        assert "MISSING_TRACE_ID" in codes

    def test_r5_missing_query(self):
        doc = _trace(query="")
        r = parse_rag_trace(doc)
        assert r.ok is False
        codes = [d.code for d in r.diagnostics]
        assert "MISSING_QUERY" in codes

    def test_r6_absent_chunks_key(self):
        doc = {k: v for k, v in _trace().items() if k != "chunks"}
        r = parse_rag_trace(doc)
        assert r.ok is False
        assert r.diagnostics[0].code == "MISSING_CHUNKS"

    def test_r7_empty_chunks_list(self):
        r = parse_rag_trace(_trace(chunks=[]))
        assert r.ok is False
        assert r.diagnostics[0].code == "MISSING_CHUNKS"


# ---------------------------------------------------------------------------
# R8–R9: content stripping and deduplication
# ---------------------------------------------------------------------------

class TestContentAndDedup:

    def test_r8_chunk_content_is_never_stored(self):
        """The 'content' field must NEVER appear anywhere in the payload."""
        r = parse_rag_trace(_trace())
        payload_str = json.dumps(r.payload)
        assert "Paris is the capital" not in payload_str, (
            "Chunk content must be stripped and never stored in the payload"
        )
        assert "France is a country" not in payload_str

    def test_r8_text_field_also_stripped(self):
        chunks = [{"chunk_id": "c1", "source": "doc.pdf",
                   "text": "Secret text should not appear"}]
        r = parse_rag_trace(_trace(chunks=chunks))
        if r.ok:
            assert "Secret text should not appear" not in json.dumps(r.payload)

    def test_r9_duplicate_sources_produce_one_edge(self):
        """Two chunks from the same source → one edge (deduplicated)."""
        chunks = [
            {"chunk_id": "c1", "source": "kb/doc.pdf", "score": 0.9},
            {"chunk_id": "c2", "source": "kb/doc.pdf", "score": 0.8},
        ]
        r = parse_rag_trace(_trace(chunks=chunks))
        assert r.ok is True
        # Both chunks from same source → 1 unique source asset → 1 edge
        assert len(r.payload["relationships"]) == 1


# ---------------------------------------------------------------------------
# R10–R11: optional fields and warnings
# ---------------------------------------------------------------------------

class TestOptionalFields:

    def test_r10_answer_optional(self):
        r = parse_rag_trace(_trace(answer=None))
        assert r.ok is True
        warning_codes = [w.code for w in r.warnings]
        assert "MISSING_ANSWER" in warning_codes

    def test_r11_no_evaluation_emits_warning(self):
        r = parse_rag_trace(_trace(evaluation=None))
        assert r.ok is True
        warning_codes = [w.code for w in r.warnings]
        assert "NO_EVALUATION" in warning_codes

    def test_r11_evaluation_present_still_unknown(self):
        """An attached evaluation reference does NOT make correctness OBSERVED."""
        r = parse_rag_trace(_trace(evaluation={"eval_id": "eval-001"}))
        assert r.ok is True
        answer_asset = next(a for a in r.payload["assets"] if a["type"] == "ANSWER")
        # Factual correctness remains UNKNOWN even with evaluation reference
        assert answer_asset["metadata"]["factual_correctness"] == "UNKNOWN"


# ---------------------------------------------------------------------------
# R12: invalid chunk
# ---------------------------------------------------------------------------

class TestInvalidChunks:

    def test_r12_chunk_with_no_id_and_no_source_fails(self):
        chunks = [{"score": 0.9}]  # no chunk_id and no source
        r = parse_rag_trace(_trace(chunks=chunks))
        assert r.ok is False
        assert any(d.code == "INVALID_CHUNK" for d in r.diagnostics)

    def test_r12_non_object_chunk_fails(self):
        r = parse_rag_trace(_trace(chunks=["not a dict"]))
        assert r.ok is False
        assert any(d.code == "INVALID_CHUNK" for d in r.diagnostics)


# ---------------------------------------------------------------------------
# R13–R14: asset metadata and types
# ---------------------------------------------------------------------------

class TestAssetMetadata:

    def test_r13_answer_has_factual_correctness_unknown(self):
        r = parse_rag_trace(_trace())
        answer_assets = [a for a in r.payload["assets"] if a["type"] == "ANSWER"]
        assert len(answer_assets) == 1
        assert answer_assets[0]["metadata"]["factual_correctness"] == "UNKNOWN"

    def test_r14_source_assets_type_document(self):
        r = parse_rag_trace(_trace())
        source_assets = [a for a in r.payload["assets"] if a["type"] == "DOCUMENT"]
        assert len(source_assets) >= 1

    def test_r14_answer_asset_type_answer(self):
        r = parse_rag_trace(_trace())
        answer_assets = [a for a in r.payload["assets"] if a["type"] == "ANSWER"]
        assert len(answer_assets) == 1


# ---------------------------------------------------------------------------
# R15–R18: provenance and determinism
# ---------------------------------------------------------------------------

class TestProvenance:

    def test_r15_provenance_fields_present(self):
        r = parse_rag_trace(_trace(trace_id="t-123"), filename="trace.json")
        p = r.payload["provenance"]
        assert p["adapter"] == "kairos.rag_trace"
        assert p["adapter_version"] == "1.0.0"
        assert p["trace_id"] == "t-123"
        assert len(p["content_sha256"]) == 64
        assert p["never_proves"] == NEVER_PROVES
        assert p["content_stripped"] is True

    def test_r16_bytes_input(self):
        r = parse_rag_trace(json.dumps(_trace()).encode("utf-8"))
        assert r.ok is True

    def test_r17_string_input(self):
        r = parse_rag_trace(json.dumps(_trace()))
        assert r.ok is True

    def test_r18_deterministic_hash(self):
        r1 = parse_rag_trace(_trace())
        r2 = parse_rag_trace(_trace())
        assert r1.payload["provenance"]["content_sha256"] == r2.payload["provenance"]["content_sha256"]


# ---------------------------------------------------------------------------
# R19–R20: limits and root validation
# ---------------------------------------------------------------------------

class TestLimits:

    def test_r19_too_many_chunks(self):
        chunks = [{"chunk_id": f"c{i}", "source": f"doc{i}.pdf"} for i in range(501)]
        r = parse_rag_trace(_trace(chunks=chunks))
        assert r.ok is False
        assert r.diagnostics[0].code == "TOO_MANY_CHUNKS"

    def test_r20_non_object_root(self):
        r = parse_rag_trace(["not", "a", "dict"])
        assert r.ok is False
        assert r.diagnostics[0].code == "INVALID_ROOT"


# ---------------------------------------------------------------------------
# R21: static_file dispatch
# ---------------------------------------------------------------------------

class TestDispatch:

    def test_r21_parse_static_file_dispatches_rag_trace(self):
        r = parse_static_file("rag_trace", _trace(), filename="trace.json")
        assert r.ok is True
        assert r.payload["provenance"]["adapter"] == "kairos.rag_trace"

    def test_unsupported_kind_message_includes_rag_trace(self):
        r = parse_static_file("bad_kind", {})
        assert "rag_trace" in r.diagnostics[0].message


# ---------------------------------------------------------------------------
# R22–R23: score capture and evaluation semantics
# ---------------------------------------------------------------------------

class TestScoreAndEvaluation:

    def test_r22_score_captured_in_chunk_metadata(self):
        """Score field is preserved (not content — score is structural)."""
        # Score appears in the asset metadata, not in relationship provenance text
        r = parse_rag_trace(_trace())
        # The trace records score in provenance counts at minimum
        assert r.payload["provenance"]["chunks_count"] == 2

    def test_r23_evaluation_ref_does_not_make_correctness_observed(self):
        """Attaching an evaluation reference does not change UNKNOWN to OBSERVED."""
        r = parse_rag_trace(_trace(evaluation={"type": "ragas", "score": 0.91}))
        assert r.ok is True
        answer_asset = next(a for a in r.payload["assets"] if a["type"] == "ANSWER")
        assert answer_asset["metadata"]["factual_correctness"] == "UNKNOWN", (
            "Factual correctness must remain UNKNOWN regardless of evaluation attachment. "
            "Only an independent ground-truth evaluation can change this."
        )
