import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from signalai.development_export import export_development_operations
from signalai.development_orchestrator import (
    DevelopmentOrchestrator, dependency_fingerprint, load_or_migrate_operations,
    select_development_action, _reconcile_dependencies,
)
from signalai.schemas import SignalState
from signalai.schemas.development_ops import (
    DevelopmentActionType, DevelopmentWorkStatus, EvidenceGapStatus,
)
from signalai.schemas.live import MatterStatus
import pytest


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)


class NoModelCalls:
    def generate(self, **kwargs):
        raise AssertionError("deterministic development work must not invoke a reviewer panel")


def _prepared(tmp_path: Path) -> Path:
    for name in ("state", "runs", "public", "data"):
        source = ROOT / name
        if source.exists():
            shutil.copytree(source, tmp_path / name)
    return tmp_path


def test_blocked_high_priority_matter_does_not_starve_open_matter():
    operations, docket, _ = load_or_migrate_operations(ROOT, now=NOW)
    potency = next(item for item in docket.matters if "potency-identity" in item.matter_id)
    assert potency.status is MatterStatus.BLOCKED
    # Once its deterministic work packet is awaiting external input, scheduling
    # proceeds to the next review-ready matter rather than repeating potency.
    operations = operations.model_copy(update={
        "work_items": [item.model_copy(update={"status": DevelopmentWorkStatus.AWAITING_EXTERNAL_INPUT}) for item in operations.work_items]
    })
    selected = select_development_action(operations, docket)
    assert selected.action_type is DevelopmentActionType.REVIEW_READY_MATTER
    assert selected.matter_id == "matter-cognition-aging-model"


def test_unchanged_gap_is_deduplicated_and_dependency_aware():
    operations, docket, scientific = load_or_migrate_operations(ROOT, now=NOW)
    gap = operations.evidence_gaps[0]
    assert len({item.gap_id for item in operations.evidence_gaps}) == 1
    assert dependency_fingerprint(gap, scientific) == gap.last_reviewed_dependency_fingerprint
    unrelated = scientific.evidence[0].model_copy(update={"evidence_id": "ev-unrelated-new"})
    with_unrelated = scientific.model_copy(update={"evidence": [*scientific.evidence, unrelated]})
    assert dependency_fingerprint(gap, with_unrelated) == gap.last_reviewed_dependency_fingerprint


def test_declared_new_evidence_reopens_dependency_fingerprint():
    operations, _, scientific = load_or_migrate_operations(ROOT, now=NOW)
    gap = operations.evidence_gaps[0]
    candidate = scientific.evidence[0].model_copy(update={"evidence_id": "ev-approved-potency-result"})
    declared = gap.model_copy(update={"candidate_evidence_ids": [candidate.evidence_id]})
    before = dependency_fingerprint(declared, scientific)
    after = dependency_fingerprint(
        declared, scientific.model_copy(update={"evidence": [*scientific.evidence, candidate]})
    )
    assert before != after


def test_only_relevant_dependency_change_reopens_blocked_matter():
    operations, docket, scientific = load_or_migrate_operations(ROOT, now=NOW)
    gap = operations.evidence_gaps[0]
    candidate = scientific.evidence[0].model_copy(update={"evidence_id": "ev-approved-potency-result"})
    declared = gap.model_copy(update={"candidate_evidence_ids": [candidate.evidence_id]})
    baseline = dependency_fingerprint(declared, scientific)
    blocked_gap = declared.model_copy(update={
        "status": EvidenceGapStatus.BLOCKED_ON_EXTERNAL_INPUT,
        "dependency_fingerprint": baseline,
        "last_reviewed_dependency_fingerprint": baseline,
    })
    operations = operations.model_copy(update={"evidence_gaps": [blocked_gap]})
    unchanged_ops, unchanged_docket = _reconcile_dependencies(operations, docket, scientific, NOW)
    assert unchanged_ops.evidence_gaps[0].status is EvidenceGapStatus.BLOCKED_ON_EXTERNAL_INPUT
    assert next(item for item in unchanged_docket.matters if item.matter_id == gap.matter_id).status is MatterStatus.BLOCKED
    changed_scientific = scientific.model_copy(update={"evidence": [*scientific.evidence, candidate]})
    reopened_ops, reopened_docket = _reconcile_dependencies(operations, docket, changed_scientific, NOW)
    assert reopened_ops.evidence_gaps[0].status is EvidenceGapStatus.ACTIONABLE
    assert next(item for item in reopened_docket.matters if item.matter_id == gap.matter_id).status is MatterStatus.OPEN


def test_persisted_migration_is_idempotent_without_duplicate_gap(tmp_path):
    root = _prepared(tmp_path)
    (root / "state/development-operations.json").unlink(missing_ok=True)
    first, docket, _ = load_or_migrate_operations(root, now=NOW)
    from signalai.storage import publish_json
    publish_json(root / "state/development-operations.json", first)
    publish_json(root / "state/development-docket.json", docket)
    second, _, _ = load_or_migrate_operations(root, now=NOW + timedelta(days=1))
    assert [item.gap_id for item in second.evidence_gaps] == ["gap-potency-identity-characterization"]
    assert second.evidence_gaps[0].related_review_ids == first.evidence_gaps[0].related_review_ids


def test_deterministic_work_cycle_preserves_scientific_state_and_avoids_model(tmp_path):
    root = _prepared(tmp_path)
    (root / "state/development-operations.json").unlink(missing_ok=True)
    before = (root / "state/signal-state.json").read_bytes()
    check = DevelopmentOrchestrator(
        client=NoModelCalls(), root=root, now_factory=lambda: NOW
    ).run(run_id="run-development-check")
    assert check.action.action_type is DevelopmentActionType.IDENTIFY_EVIDENCE_REQUIREMENTS
    assert not check.material_change
    assert (root / "state/signal-state.json").read_bytes() == before
    assert (root / "development-runs/run-development-check/99-development-complete.json").exists()
    payload = json.loads((root / "public/signal-state.json").read_text())
    assert payload["developmentOperations"]["unresolvedEvidenceGapCount"] == 1
    assert payload["developmentOperations"]["simulationStatus"] == "on_demand"
    serialized = json.dumps(payload["developmentOperations"])
    assert "prompt" not in serialized.lower()
    assert "api" not in serialized.lower()


def test_no_actionable_work_is_successful_idle():
    operations, docket, _ = load_or_migrate_operations(ROOT, now=NOW)
    operations = operations.model_copy(update={
        "work_items": [item.model_copy(update={"status": DevelopmentWorkStatus.AWAITING_EXTERNAL_INPUT}) for item in operations.work_items]
    })
    docket = docket.model_copy(update={
        "matters": [item.model_copy(update={"status": MatterStatus.BLOCKED}) if item.status is MatterStatus.OPEN else item for item in docket.matters]
    })
    selection = select_development_action(operations, docket)
    assert selection.action_type is DevelopmentActionType.NO_ACTIONABLE_WORK


def test_real_review_infrastructure_failure_remains_a_failure(tmp_path):
    root = _prepared(tmp_path)
    operations, docket, _ = load_or_migrate_operations(root, now=NOW)
    operations = operations.model_copy(update={
        "work_items": [item.model_copy(update={"status": DevelopmentWorkStatus.AWAITING_EXTERNAL_INPUT}) for item in operations.work_items]
    })
    from signalai.storage import publish_json
    publish_json(root / "state/development-operations.json", operations)
    publish_json(root / "state/development-docket.json", docket)

    class FailedAPI:
        def generate(self, **kwargs):
            raise RuntimeError("network unavailable")

    before = (root / "state/signal-state.json").read_bytes()
    with pytest.raises(RuntimeError, match="network unavailable"):
        DevelopmentOrchestrator(client=FailedAPI(), root=root, now_factory=lambda: NOW).run(
            run_id="run-review-network-failure"
        )
    assert (root / "state/signal-state.json").read_bytes() == before
    assert (root / "development-runs/run-review-network-failure/01-selected-action.json").exists()


def test_public_operations_counts_blockers_without_private_payloads():
    operations, docket, _ = load_or_migrate_operations(ROOT, now=NOW)
    public = export_development_operations(operations, docket)
    assert public.unresolved_evidence_gap_count == 1
    assert public.blocked_matter_count == 1
    assert public.simulation_status == "on_demand"


def test_default_workflow_pauses_hypothesis_and_simulation_generation():
    workflow = (ROOT / ".github/workflows/daily-signalai.yml").read_text()
    assert "inputs.run_design_lab" in workflow
    assert "inputs.run_clinic_simulation" in workflow
    assert "Persist validated development stage" in workflow
    assert workflow.index("Persist validated development stage") < workflow.index("molecular-atlas-discover")
