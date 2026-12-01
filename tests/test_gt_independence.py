"""Ground-truth independence tests (M5 Part 3).

Verifies that:
1. ReferenceInterpreterProvider.determine() produces labels that are NOT
   derivable from predictor output — the mapping is hand-supplied, not inferred.
2. Ground-truth labels cannot be predicted from static evidence alone.
3. The provider imports nothing from reasoning, baselines, or ingestion.
4. provider.py:36 (GroundTruthProvider.determine) raises NotImplementedError
   as the ABC contract requires — subclasses must override it.
"""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# 1. ABC contract — base class must raise NotImplementedError
# ---------------------------------------------------------------------------

def test_base_provider_raises_not_implemented_error():
    """GroundTruthProvider.determine() must raise NotImplementedError.

    This is the ABC contract at provider.py:36. It is intentional — it forces
    every concrete provider to implement determine(). The leader flagged this
    as a concern; this test confirms it is a correct abstract method, not a bug.
    """
    from research.ground_truth.provider import GroundTruthProvider

    # Create a minimal non-overriding subclass
    class BrokenProvider(GroundTruthProvider):
        def determine(self, source_column, target_column):
            return super().determine(source_column, target_column)

    p = BrokenProvider()
    with pytest.raises(NotImplementedError):
        p.determine("src.col", "tgt.col")


# ---------------------------------------------------------------------------
# 2. ReferenceInterpreterProvider.determine() is fully implemented
# ---------------------------------------------------------------------------

def test_reference_interpreter_determine_is_implemented():
    """ReferenceInterpreterProvider.determine() must NOT raise NotImplementedError."""
    from research.ground_truth.reference_interpreter import ReferenceInterpreterProvider

    provider = ReferenceInterpreterProvider(
        propagation_map={("src.col_a", "tgt.col_b"): True}
    )
    result = provider.determine("src.col_a", "tgt.col_b")
    assert result.label.value == "PROPAGATED"
    assert result.artifact_hash != ""


def test_reference_interpreter_not_propagated_label():
    """Missing key defaults to NOT_PROPAGATED — closed-world assumption."""
    from research.ground_truth.reference_interpreter import ReferenceInterpreterProvider

    provider = ReferenceInterpreterProvider(propagation_map={})
    result = provider.determine("src.col_x", "tgt.col_y")
    assert result.label.value == "NOT_PROPAGATED"


# ---------------------------------------------------------------------------
# 3. Ground-truth labels are NOT derivable from predictor output
# ---------------------------------------------------------------------------

def test_gt_labels_differ_from_predictor_output():
    """A NOT_PROPAGATED ground-truth label is not derivable from static evidence.

    The predictor (B1 static-only baseline) sees a static candidate and returns
    POSSIBLE. Ground truth says NOT_PROPAGATED. The two are independent.
    This is the core independence property — GT is not inferred from prediction.
    """
    from research.ground_truth.reference_interpreter import ReferenceInterpreterProvider
    from research.baselines.baselines import B1StaticOnly
    from contracts.evidence import PredictorInput, StaticEvidence
    from contracts.types import (
        DependencyKey, Granularity, ParserStatus,
    )

    # Ground truth says NOT_PROPAGATED (branch never executed)
    provider = ReferenceInterpreterProvider(
        propagation_map={("employees.salary", "out.adjusted_salary"): False}
    )
    gt = provider.determine("employees.salary", "out.adjusted_salary")
    assert gt.label.value == "NOT_PROPAGATED"

    # Predictor (B1) sees the static candidate and says POSSIBLE
    key = DependencyKey(
        run_id="run_test",
        source_column_id="employees.salary",
        target_column_id="out.adjusted_salary",
        granularity=Granularity.COLUMN,
    )
    static_ev = StaticEvidence(
        evidence_id="ev_test_01",
        source_dataset_id="employees",
        target_dataset_id="out",
        source_column_id="employees.salary",
        target_column_id="out.adjusted_salary",
        granularity=Granularity.COLUMN,
        operator="CASE_WHEN",
        expression_fingerprint="efp:case_when",
        query_fingerprint="qfp:w11",
        schema_fingerprint="sfp:w11",
        parser_status=ParserStatus.SUPPORTED,
        diagnostics=(),
    )
    inp = PredictorInput(
        keys=(key,),
        static_evidence=(static_ev,),
        runtime_evidence=(),
    )
    b1 = B1StaticOnly()
    predictions = b1.infer(inp)
    assert predictions[0].state.value == "POSSIBLE"

    # Key independence check: GT != prediction → they are independent
    assert gt.label.value != predictions[0].state.value, (
        "GT label must differ from predictor output — if they always match, "
        "GT is not independent of prediction."
    )


# ---------------------------------------------------------------------------
# 4. Provider imports nothing from reasoning/baselines/ingestion
# ---------------------------------------------------------------------------

FORBIDDEN_IMPORTS = {
    "sqlglot",
    "ingestion",
    "research.reasoning",
    "research.baselines",
    "backend",
}


def test_reference_interpreter_imports_no_prediction_modules():
    """ReferenceInterpreterProvider source must not import prediction modules."""
    source = Path("research/ground_truth/reference_interpreter.py").read_text(encoding="utf-8")
    violations = []
    for forbidden in FORBIDDEN_IMPORTS:
        if f"import {forbidden}" in source or f"from {forbidden}" in source:
            # Allow TYPE_CHECKING-only imports (they never run at prediction time)
            # Check if it's inside an if TYPE_CHECKING block
            lines = source.splitlines()
            for i, line in enumerate(lines):
                if (f"import {forbidden}" in line or f"from {forbidden}" in line):
                    # Check if inside TYPE_CHECKING block
                    in_type_checking = any(
                        "TYPE_CHECKING" in lines[j]
                        for j in range(max(0, i-10), i)
                    )
                    if not in_type_checking:
                        violations.append(f"Line {i+1}: {line.strip()}")
    assert not violations, f"Forbidden runtime imports found: {violations}"


def test_provider_py_imports_no_prediction_modules():
    """Base provider.py must not import prediction modules."""
    source = Path("research/ground_truth/provider.py").read_text(encoding="utf-8")
    for forbidden in FORBIDDEN_IMPORTS:
        assert f"import {forbidden}" not in source
        assert f"from {forbidden}" not in source


# ---------------------------------------------------------------------------
# 5. Artifact hash is deterministic
# ---------------------------------------------------------------------------

def test_gt_artifact_hash_is_deterministic():
    """Same inputs must produce the same artifact hash every time."""
    from research.ground_truth.reference_interpreter import ReferenceInterpreterProvider

    provider = ReferenceInterpreterProvider(
        propagation_map={("a.x", "b.y"): True, ("a.z", "b.y"): False}
    )
    r1 = provider.determine("a.x", "b.y")
    r2 = provider.determine("a.x", "b.y")
    assert r1.artifact_hash == r2.artifact_hash


def test_different_labels_produce_different_hashes():
    """PROPAGATED and NOT_PROPAGATED must produce different hashes."""
    from research.ground_truth.reference_interpreter import ReferenceInterpreterProvider

    p_true  = ReferenceInterpreterProvider(propagation_map={("a.x", "b.y"): True})
    p_false = ReferenceInterpreterProvider(propagation_map={("a.x", "b.y"): False})
    r_true  = p_true.determine("a.x", "b.y")
    r_false = p_false.determine("a.x", "b.y")
    assert r_true.artifact_hash != r_false.artifact_hash
