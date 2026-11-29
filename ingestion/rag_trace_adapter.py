"""RAG trace ingestion adapter for the Kairos ingestion contract.

What this adapter does
──────────────────────
Parses a RAG (Retrieval-Augmented Generation) trace record and emits:
  - RUNTIME_POSITIVE evidence for each retrieved chunk → answer relationship
    (evidence_class = OBSERVED_RETRIEVAL)
  - No evidence for factual correctness — that is UNKNOWN by rule until an
    independent evaluation artifact exists

What it does NOT claim
──────────────────────
  - Retrieval OBSERVED: the trace proves a chunk was retrieved and fed to the
    model. It does NOT prove the chunk was relevant or used in the answer.
  - Factual correctness: UNKNOWN. A passing RAG trace does not mean the answer
    is factually correct, grounded, or non-hallucinatory.
  - Model behaviour: UNKNOWN. The trace records inputs and outputs but cannot
    prove what internal computation the model performed.

Evidence classification
───────────────────────
  - Retrieved chunk → answer: RUNTIME_POSITIVE, evidence_class = OBSERVED_RETRIEVAL
  - Factual correctness: not emitted (UNKNOWN by rule)

never_proves sentence (mandatory in any UI rendering this evidence)
────────────────────────────────────────────────────────────────────
  "that the retrieved chunks were relevant to the query,
   that the answer is factually correct or grounded,
   that the model did not hallucinate, or that the
   retrieval index is complete or unbiased."

Accepted input shape
──────────────────────
  {
    "trace_id":    "...",          # unique ID for this trace (required)
    "query":       "...",          # the user query (required)
    "model":       "gpt-4o",       # model identifier (optional)
    "answer":      "...",          # the generated answer (optional)
    "chunks": [                    # retrieved chunks (required, ≥1)
      {
        "chunk_id":    "...",      # unique chunk identifier (required)
        "source":      "...",      # document/dataset name (required)
        "score":       0.92,       # retrieval score (optional)
        "content":     "...",      # chunk text — NEVER stored (optional, stripped)
        "metadata":    {...}       # arbitrary chunk metadata (optional)
      }
    ],
    "tokens": {                    # token counts (optional)
      "prompt":     1200,
      "completion": 340,
      "total":      1540
    },
    "latency_ms":  430,            # end-to-end latency (optional)
    "evaluation":  null            # future: evaluation artifact reference
  }

Output format
──────────────
Returns a MetadataGraphResult with a kairos.ingest.v1-compatible payload:
  - Source assets: one per unique chunk source (document/dataset)
  - Target asset:  the answer (identified by trace_id)
  - Relationships: source → answer, edge_type = "rag_retrieved_chunk",
                   evidence_class = "OBSERVED_RETRIEVAL"
  - provenance.adapter = "kairos.rag_trace"
  - provenance.never_proves is set

Security note
──────────────
Chunk content (the actual text) is intentionally NOT stored in the asset
metadata — it may contain PII or sensitive data. Only structural metadata
(chunk_id, source, score) is stored.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from ingestion.metadata_graph import (
    CONTRACT_VERSION,
    MAX_FILE_BYTES,
    Diagnostic,
    MetadataGraphResult,
    _canonical_json,
)

ADAPTER_VERSION = "1.0.0"

NEVER_PROVES = (
    "that the retrieved chunks were relevant to the query, "
    "that the answer is factually correct or grounded, "
    "that the model did not hallucinate, "
    "or that the retrieval index is complete or unbiased."
)

MAX_CHUNKS = 500


def _load(source: bytes | str | Mapping[str, Any]) -> tuple[dict[str, Any] | None, bytes | None, Diagnostic | None]:
    if isinstance(source, bytes):
        raw = source
        if len(raw) > MAX_FILE_BYTES:
            return None, None, Diagnostic("FILE_TOO_LARGE",
                f"File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MiB limit.")
        try:
            document = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            return None, None, Diagnostic("INVALID_JSON", f"Could not parse RAG trace JSON: {exc}")
    elif isinstance(source, str):
        try:
            raw = source.encode("utf-8")
            document = json.loads(source)
        except (UnicodeEncodeError, ValueError) as exc:
            return None, None, Diagnostic("INVALID_JSON", f"Could not parse RAG trace JSON: {exc}")
        if len(raw) > MAX_FILE_BYTES:
            return None, None, Diagnostic("FILE_TOO_LARGE",
                f"File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MiB limit.")
    elif isinstance(source, Mapping):
        document = dict(source)
        try:
            raw = _canonical_json(document)
        except (TypeError, ValueError):
            raw = json.dumps(document, sort_keys=True, default=str).encode("utf-8")
    else:
        return None, None, Diagnostic("INVALID_ROOT", "RAG trace must be a JSON object.")
    if not isinstance(document, dict):
        return None, None, Diagnostic("INVALID_ROOT", "RAG trace must be a JSON object.")
    return document, raw, None


def parse_rag_trace(
    source: bytes | str | Mapping[str, Any],
    *,
    filename: str = "rag_trace.json",
) -> MetadataGraphResult:
    """Parse one RAG trace record into retrieval-lineage evidence.

    Returns a MetadataGraphResult whose payload is a kairos.ingest.v1 envelope
    where:
      - Source assets are the unique chunk sources (documents/datasets) that
        were retrieved.
      - The target asset is the generated answer, identified by trace_id.
      - Every edge has edge_type = "rag_retrieved_chunk" and
        evidence_class = "OBSERVED_RETRIEVAL".

    Factual correctness is never emitted — it is UNKNOWN by rule until an
    independent evaluation artifact exists and is attached to the trace.

    Chunk content (actual text) is stripped before storage to avoid retaining
    PII or sensitive information.
    """
    document, raw, load_error = _load(source)
    if load_error:
        return MetadataGraphResult(None, (load_error,))
    assert document is not None and raw is not None

    errors: list[Diagnostic] = []
    warnings: list[Diagnostic] = []

    # ── Required fields ───────────────────────────────────────────────────
    trace_id = str(document.get("trace_id") or "").strip()
    if not trace_id:
        errors.append(Diagnostic("MISSING_TRACE_ID",
            "RAG trace must have a trace_id field."))

    query = str(document.get("query") or "").strip()
    if not query:
        errors.append(Diagnostic("MISSING_QUERY",
            "RAG trace must have a query field."))

    raw_chunks = document.get("chunks")
    if not isinstance(raw_chunks, list) or not raw_chunks:
        errors.append(Diagnostic("MISSING_CHUNKS",
            "RAG trace must have a non-empty chunks array."))

    if errors:
        return MetadataGraphResult(None, tuple(errors))

    assert isinstance(raw_chunks, list)

    if len(raw_chunks) > MAX_CHUNKS:
        return MetadataGraphResult(None, (Diagnostic(
            "TOO_MANY_CHUNKS",
            f"Trace has {len(raw_chunks)} chunks; the limit is {MAX_CHUNKS}.",
        ),))

    # ── Optional fields ───────────────────────────────────────────────────
    model = str(document.get("model") or "").strip() or None
    answer = str(document.get("answer") or "").strip() or None
    latency_ms = document.get("latency_ms")
    if latency_ms is not None and not isinstance(latency_ms, (int, float)):
        latency_ms = None
    tokens = document.get("tokens") or {}
    if not isinstance(tokens, dict):
        tokens = {}
    evaluation_ref = document.get("evaluation")  # future: evaluation artifact

    if answer is None:
        warnings.append(Diagnostic(
            "MISSING_ANSWER",
            "No answer field in the trace. The answer asset will be recorded "
            "as a placeholder; evidence edges will still be created.",
        ))

    if evaluation_ref is None:
        warnings.append(Diagnostic(
            "NO_EVALUATION",
            "No evaluation artifact is attached to this trace. "
            "Factual correctness is UNKNOWN — it cannot be determined from "
            "the trace alone.",
        ))

    # ── Parse chunks ──────────────────────────────────────────────────────
    source_assets: dict[str, dict[str, Any]] = {}  # keyed by asset_id
    chunk_records: list[dict[str, Any]] = []
    chunk_errors: list[Diagnostic] = []

    for index, chunk in enumerate(raw_chunks):
        path = f"chunks[{index}]"
        if not isinstance(chunk, dict):
            chunk_errors.append(Diagnostic("INVALID_CHUNK",
                f"Chunk at {path} is not an object.", path))
            continue

        chunk_id = str(chunk.get("chunk_id") or "").strip()
        chunk_source = str(chunk.get("source") or "").strip()

        if not chunk_id and not chunk_source:
            chunk_errors.append(Diagnostic("INVALID_CHUNK",
                f"Chunk at {path} has neither chunk_id nor source.", path))
            continue

        # Strip content — never store raw text
        score = chunk.get("score")
        if score is not None and not isinstance(score, (int, float)):
            score = None

        # Safe metadata: everything except "content" / "text" / "page_content"
        safe_meta: dict[str, Any] = {}
        for k, v in (chunk.get("metadata") or {}).items():
            if str(k).lower() not in {"content", "text", "page_content",
                                       "passage", "body", "raw_text"}:
                safe_meta[k] = v

        source_key = chunk_source or chunk_id
        asset_id = f"rag-source:{hashlib.sha256(source_key.encode()).hexdigest()[:20]}"

        source_assets.setdefault(asset_id, {
            "id": asset_id,
            "qualified_name": f"rag/source/{source_key}",
            "name": source_key.rsplit("/", 1)[-1] or source_key,
            "namespace": "rag/retrieval-source",
            "type": "DOCUMENT",
            "kind": "source",
            "metadata": {
                "source": chunk_source,
                "inferred_from": "rag_trace_chunks",
                "never_proves": NEVER_PROVES,
            },
        })

        chunk_records.append({
            "chunk_id": chunk_id,
            "source": chunk_source,
            "asset_id": asset_id,
            "score": score,
            "metadata": safe_meta,
            # content intentionally NOT stored
        })

    if chunk_errors:
        # Collect all chunk errors and fail
        return MetadataGraphResult(None, tuple(chunk_errors))

    if not source_assets:
        return MetadataGraphResult(None, (Diagnostic(
            "NO_VALID_CHUNKS",
            "No valid chunks could be parsed from the trace.",
        ),))

    # ── Answer asset (target) ─────────────────────────────────────────────
    answer_asset_id = f"rag-answer:{trace_id}"
    answer_asset: dict[str, Any] = {
        "id": answer_asset_id,
        "qualified_name": f"rag/answer/{trace_id}",
        "name": f"answer:{trace_id}",
        "namespace": f"rag/model/{model}" if model else "rag/answer",
        "type": "ANSWER",
        "kind": "output",
        "metadata": {
            "trace_id": trace_id,
            "model": model,
            "query_hash": hashlib.sha256(query.encode()).hexdigest()[:16],
            "tokens": tokens,
            "latency_ms": latency_ms,
            "has_answer": answer is not None,
            "has_evaluation": evaluation_ref is not None,
            "factual_correctness": "UNKNOWN",
            "inferred_from": "rag_trace",
            "never_proves": NEVER_PROVES,
            # answer text intentionally NOT stored
        },
    }

    # ── Relationships ─────────────────────────────────────────────────────
    # Deduplicate: one edge per unique source asset → answer
    seen_edges: set[str] = set()
    relationships: list[dict[str, Any]] = []
    for asset_id in source_assets:
        edge_key = f"{asset_id}:{answer_asset_id}"
        if edge_key in seen_edges:
            continue
        seen_edges.add(edge_key)
        relationships.append({
            "source_id": asset_id,
            "target_id": answer_asset_id,
            "edge_type": "rag_retrieved_chunk",
            "evidence_class": "OBSERVED_RETRIEVAL",
            "provenance": (
                f"RAG trace {trace_id}: chunk retrieved and fed to model — OBSERVED_RETRIEVAL. "
                "never_proves: " + NEVER_PROVES
            ),
        })

    content_sha256 = hashlib.sha256(raw).hexdigest()

    all_assets = list(source_assets.values()) + [answer_asset]

    envelope: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "source": {
            "kind": "rag_trace",
            "ref": f"rag:{trace_id}",
        },
        "assets": all_assets,
        "relationships": relationships,
        "runs": [],
        "evidence": [],
        "diagnostics": [],
        "provenance": {
            "adapter": "kairos.rag_trace",
            "adapter_version": ADAPTER_VERSION,
            "original_filename": filename,
            "content_sha256": content_sha256,
            "trace_id": trace_id,
            "model": model,
            "chunks_count": len(raw_chunks),
            "unique_sources_count": len(source_assets),
            "has_evaluation": evaluation_ref is not None,
            "never_proves": NEVER_PROVES,
            "evidence_class": "OBSERVED_RETRIEVAL",
            "content_stripped": True,
        },
    }

    return MetadataGraphResult(envelope, (), tuple(warnings))
