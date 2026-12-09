import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from signalai.publisher import build_current_public_state
from signalai.schemas.therapeutic_frontiers import (
    KnowledgeFinding, KnowledgeStatementType, QualificationStatus,
    QualitativeAssessment, ResearchDirectionLifecycle, TherapeuticFrontiersWorkspace,
)
from signalai.therapeutic_frontiers import (
    FLAGSHIP_DIRECTION_ID, allocate_portfolio_research_if_due, export_frontiers, initial_frontiers,
    initialize_and_publish_frontiers,
    revise_knowledge_profile, select_portfolio_research,
    transition_research_direction,
)


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def test_retrospective_profiles_and_directions_are_persistent_and_source_grounded():
    workspace = initial_frontiers(ROOT, now=NOW)
    assert len(workspace.knowledge_profiles) == 7
    assert len(workspace.research_directions) == 6
    assert workspace.operator_selected_flagship_program_id == "SGL-001"
    external = [
        finding for profile in workspace.knowledge_profiles for finding in profile.findings
        if finding.statement_type is KnowledgeStatementType.EXTERNAL_FINDING
    ]
    assert external and all(item.source_ids for item in external)
    assert all(len(item.revisions) == 1 for item in workspace.knowledge_profiles)


def test_knowledge_revision_deduplicates_unchanged_understanding():
    profile = initial_frontiers(ROOT, now=NOW).knowledge_profiles[0]
    same = revise_knowledge_profile(
        profile, updated_understanding=profile.current_understanding,
        source_ids=profile.supporting_source_ids, reason="No new input.", now=NOW + timedelta(days=1),
    )
    assert same == profile
    changed = revise_knowledge_profile(
        profile, updated_understanding=profile.current_understanding + " A new bounded qualification was recorded.",
        source_ids=profile.supporting_source_ids, reason="Material source-grounded clarification.", now=NOW + timedelta(days=1),
    )
    assert len(changed.revisions) == len(profile.revisions) + 1


def test_evidence_finding_without_source_is_rejected():
    with pytest.raises(ValidationError, match="require source"):
        KnowledgeFinding(
            finding_id="finding-invalid", statement_type=KnowledgeStatementType.EXTERNAL_FINDING,
            statement="Unsupported external assertion.", qualification_status=QualificationStatus.RESEARCH_QUALIFIED,
        )


def test_cross_direction_sources_are_references_not_duplicated_records():
    workspace = initial_frontiers(ROOT, now=NOW)
    source_ids = [source for item in workspace.research_directions for source in item.supporting_source_ids]
    assert source_ids.count("atlas-source-6a876568ea4652b5") >= 1
    payload = workspace.model_dump(mode="json")
    assert "sources" not in payload
    atlas = json.loads((ROOT / "state/molecular-atlas.json").read_text())
    assert len({item["source_id"] for item in atlas["sources"]}) == len(atlas["sources"])


def test_comparative_assessment_preserves_unknowns_without_new_numeric_score():
    workspace = initial_frontiers(ROOT, now=NOW)
    supported = [item for assessment in workspace.comparative_assessments for item in assessment.criteria if item.assessment is not QualitativeAssessment.UNKNOWN]
    assert supported and all(item.source_ids for item in supported)
    lnp = next(x for x in workspace.comparative_assessments if x.direction_id == "frontier-lipid-nanoparticle")
    assert all(item.assessment is QualitativeAssessment.UNKNOWN for item in lnp.criteria)
    assert all(item.source_ids == [] for item in lnp.criteria)
    assert "score" not in json.dumps(lnp.model_dump(mode="json")).lower()


def test_consequential_lifecycle_transitions_require_human_approval():
    direction = initial_frontiers(ROOT, now=NOW).research_directions[2]
    with pytest.raises(ValueError, match="SignalRB review and human approval"):
        transition_research_direction(direction, ResearchDirectionLifecycle.LEAD_RECOMMENDATION, now=NOW)
    approved = transition_research_direction(
        direction, ResearchDirectionLifecycle.HUMAN_APPROVED_PROGRAM,
        human_approved=True, signal_rb_review_id="signalrb-reviewed-frontier", now=NOW,
    )
    assert approved.lifecycle_status is ResearchDirectionLifecycle.HUMAN_APPROVED_PROGRAM
    assert approved.approval_status.value == "approved"


def test_dependency_aware_scheduler_preserves_flagship_attention_and_cooldown():
    workspace = initial_frontiers(ROOT, now=NOW)
    assert select_portfolio_research(workspace.model_copy(update={"research_allocations": []}), now=NOW).direction_id == FLAGSHIP_DIRECTION_ID
    alternative = select_portfolio_research(workspace, flagship_allocation=0.5, now=NOW)
    assert alternative.direction_id == "frontier-primed-msc-secretome-ev"
    assert alternative.direction_id != workspace.research_allocations[-1].selected_direction_id


def test_weekly_allocation_adds_one_direction_query_not_daily_output(tmp_path):
    (tmp_path / "state").mkdir()
    for name in (
        "signal-state.json", "molecular-atlas.json", "design-lab.json", "live-runs.json",
        "development-operations.json", "development-docket.json", "product-strategy.json",
    ):
        shutil.copy2(ROOT / "state" / name, tmp_path / "state" / name)
    initialize_and_publish_frontiers(tmp_path, now=NOW)
    unchanged = allocate_portfolio_research_if_due(tmp_path, now=NOW + timedelta(days=1))
    assert len(unchanged.research_allocations) == 1
    advanced = allocate_portfolio_research_if_due(tmp_path, now=NOW + timedelta(days=8), flagship_allocation=0.5)
    assert len(advanced.research_allocations) == 2
    assert advanced.research_allocations[-1].selected_direction_id == "frontier-primed-msc-secretome-ev"
    atlas = json.loads((tmp_path / "state/molecular-atlas.json").read_text())
    assert any(item.get("direction_id") == "frontier-primed-msc-secretome-ev" for item in atlas["targeted_queries"])


def test_unchanged_initialization_does_not_duplicate_learning_or_revisions(tmp_path):
    (tmp_path / "state").mkdir()
    for name in (
        "signal-state.json", "molecular-atlas.json", "design-lab.json", "live-runs.json",
        "development-operations.json", "development-docket.json", "product-strategy.json",
    ):
        shutil.copy2(ROOT / "state" / name, tmp_path / "state" / name)
    first = initialize_and_publish_frontiers(tmp_path, now=NOW)
    state_bytes = (tmp_path / "state/therapeutic-frontiers.json").read_bytes()
    second = initialize_and_publish_frontiers(tmp_path, now=NOW + timedelta(days=1))
    assert first == second
    assert (tmp_path / "state/therapeutic-frontiers.json").read_bytes() == state_bytes
    assert len(second.learning_events) == 2
    assert sum(len(item.revisions) for item in second.knowledge_profiles) == 7


def test_public_export_is_sanitized_and_preserves_canonical_sgl001_state():
    scientific_before = (ROOT / "state/signal-state.json").read_bytes()
    workspace = initial_frontiers(ROOT, now=NOW)
    public = export_frontiers(workspace)
    serialized = json.dumps(public.model_dump(mode="json"), sort_keys=True).lower()
    for forbidden in ("source_excerpt", "source_passage", "prompt", "chain_of_thought", "api_metadata", "model_response"):
        assert forbidden not in serialized
    assert (ROOT / "state/signal-state.json").read_bytes() == scientific_before


def test_complete_public_state_contains_frontiers_and_remains_backward_compatible():
    public = build_current_public_state(ROOT, generated_at=NOW)
    payload = public.model_dump(mode="json", by_alias=True)
    assert len(payload["therapeuticFrontiers"]["research_directions"]) == 6
    for existing in ("cargo", "formulation", "jurisdictions", "molecularAtlas", "productStrategy", "signalRB"):
        assert existing in payload


def test_workspace_rejects_missing_direction_assessment():
    workspace = initial_frontiers(ROOT, now=NOW)
    with pytest.raises(ValidationError, match="every research direction"):
        TherapeuticFrontiersWorkspace.model_validate(
            workspace.model_copy(update={"comparative_assessments": workspace.comparative_assessments[:-1]}).model_dump(mode="python")
        )
