import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from signalai.schemas import PublicSignalState


EXPECTED_TOP_LEVEL_FIELDS = {
    "generatedAt",
    "version",
    "status",
    "program",
    "changes",
    "loop",
    "evidence",
    "hypotheses",
    "risks",
    "decisions",
    "currentHypothesis",
    "latestRun",
    "aiRB",
    "signalRB",
    "flagshipProgram",
    "cargo",
    "formulation",
    "manufacturing",
    "jurisdictions",
    "clinicalNetwork",
    "clinicIntelligence",
    "product",
    "intelligenceFeed",
    "liveIntelligence",
    "clinicSimulation",
    "designLab",
    "productStrategy",
    "clinicalNetworkOpportunity",
    "molecularAtlas",
    "developmentOperations",
    "therapeuticFrontiers",
}


def test_generated_public_payload_matches_frontend_contract() -> None:
    path = Path(__file__).resolve().parents[1] / "public" / "signal-state.json"
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert set(payload) == EXPECTED_TOP_LEVEL_FIELDS
    validated = PublicSignalState.model_validate(payload)
    assert validated.program.program_id == "SGL-001"
    assert len(validated.program.claims) >= 3
    assert validated.program.current_formulation_hypothesis
    assert validated.program.development_focus == "Neuroregeneration and cognitive function"
    assert validated.program.lead_indication == "Not yet selected"
    assert validated.program.largest_unresolved_risk
    assert validated.program.next_proposed_action
    assert len(validated.changes) == 1
    assert isinstance(validated.changes, list)
    assert isinstance(validated.evidence, list)
    assert isinstance(validated.hypotheses, list)
    assert 2 <= len(validated.risks) <= 3
    assert isinstance(validated.decisions, list)
    assert validated.current_hypothesis is not None
    assert validated.latest_run is not None
    assert validated.airb is not None
    assert validated.airb.run_id == validated.latest_run.run_id
    assert validated.cargo is not None
    assert validated.product_strategy is not None
    assert validated.molecular_atlas is not None
    assert validated.therapeutic_frontiers is not None
    assert len(validated.therapeutic_frontiers.research_directions) == 6
    assert len(validated.molecular_atlas.layers) == 9
    assert "not validated" in validated.molecular_atlas.disclaimer
    assert len(validated.product_strategy.candidates) == 5
    assert len(validated.cargo.theoretical_moa.steps) == 9
    assert [step.step for step in validated.cargo.theoretical_moa.steps] == list(range(1, 10))
    assert "not an established" in validated.cargo.theoretical_moa.disclaimer
    assert validated.formulation is not None
    assert validated.jurisdictions is not None
    assert validated.clinical_network is not None
    assert validated.clinic_intelligence is not None
    assert validated.product is not None
    assert isinstance(validated.intelligence_feed, list)
    assert validated.live_intelligence is not None
    assert validated.live_intelligence.latest_run is not None
    assert set(validated.latest_run.stages.model_dump(by_alias=True)) == {
        "evidence",
        "claims",
        "hypothesis",
        "critique",
        "decision",
        "nextAction",
    }


def test_public_payload_rejects_an_unexpected_top_level_field() -> None:
    path = Path(__file__).resolve().parents[1] / "public" / "signal-state.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["unexpected"] = True

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        PublicSignalState.model_validate(payload)
