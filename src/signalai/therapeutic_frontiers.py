"""Cumulative SGL-001 knowledge synthesis and exploratory therapeutic portfolio."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from signalai.schemas.design_lab import DesignLabWorkspace
from signalai.schemas.development_ops import DevelopmentOperationsState
from signalai.schemas.models import ApprovalStatus, SignalState
from signalai.schemas.live import LiveRunHistory
from signalai.schemas.molecular_atlas import MolecularAtlasWorkspace
from signalai.schemas.molecular_atlas import TargetedResearchQuery
from signalai.schemas.product_strategy import ProductStrategyWorkspace
from signalai.schemas.therapeutic_frontiers import (
    ComparativeFrontierAssessment, FrontierCriterion, FrontierCriterionAssessment,
    KnowledgeConfidence, KnowledgeDomain, KnowledgeFinding, KnowledgeRevision,
    KnowledgeStatementType, LearningEventType, PortfolioResearchAllocation,
    PublicTherapeuticFrontiers, QualificationStatus, QualitativeAssessment,
    ResearchDirection, ResearchDirectionLifecycle, ScientificKnowledgeProfile,
    ScientificLearningEvent, TherapeuticFrontiersWorkspace, RetrospectiveInventorySummary,
)
from signalai.storage import publish_json


OBJECTIVE_ID = "therapeutic-objective-sgl001"
FLAGSHIP_DIRECTION_ID = "frontier-native-msc-secretome-ev"

LIFECYCLE_REQUIREMENTS = {
    ResearchDirectionLifecycle.EXPLORATORY: ["A bounded rationale and unresolved question are recorded."],
    ResearchDirectionLifecycle.UNDER_INVESTIGATION: ["A decision-relevant question and targeted research plan are recorded."],
    ResearchDirectionLifecycle.RESEARCH_QUALIFIED: ["At least one source-grounded insight and explicit limitations have passed provenance validation."],
    ResearchDirectionLifecycle.PRIORITIZED: ["Comparative review identifies decision value without failed integrity gates; human priority review is recorded."],
    ResearchDirectionLifecycle.LEAD_RECOMMENDATION: ["SignalRB comparative review and explicit human approval are required."],
    ResearchDirectionLifecycle.PARKED: ["Reason, unresolved dependency, and reactivation condition are recorded."],
    ResearchDirectionLifecycle.REJECTED: ["Source-grounded rationale and review record are retained."],
    ResearchDirectionLifecycle.HUMAN_APPROVED_PROGRAM: ["Human approval, formal program charter, evidence boundaries, and development gates are recorded."],
}


def frontier_input_fingerprint(root: Path) -> str:
    """Hash only substantive upstream knowledge and review inputs."""

    selected = {}
    fields = {
        "state/signal-state.json": ("evidence", "claims", "hypothesis", "risks", "decision"),
        "state/molecular-atlas.json": ("sources", "scientific_insights", "insight_revisions"),
        "state/design-lab.json": ("reviewed_hypotheses", "proposed_experiments", "parked_hypothesis_ids", "rejected_hypothesis_ids"),
        "state/live-runs.json": ("runs",),
        "state/development-operations.json": ("evidence_gaps", "work_items"),
        "state/product-strategy.json": ("therapeutic_objective", "candidates", "latest_determination", "assessment_history"),
    }
    for relative, keys in fields.items():
        payload = json.loads((root / relative).read_text())
        selected[relative] = {key: payload.get(key) for key in keys}
    return hashlib.sha256(json.dumps(selected, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def transition_research_direction(
    direction: ResearchDirection,
    target: ResearchDirectionLifecycle,
    *,
    human_approved: bool = False,
    signal_rb_review_id: str | None = None,
    now: datetime | None = None,
) -> ResearchDirection:
    """Apply a bounded lifecycle transition; consequential promotion is human-gated."""

    if target in {ResearchDirectionLifecycle.LEAD_RECOMMENDATION, ResearchDirectionLifecycle.HUMAN_APPROVED_PROGRAM} and (
        not human_approved or signal_rb_review_id is None
    ):
        raise ValueError("SignalRB review and human approval are required for lead or formal-program promotion")
    return ResearchDirection.model_validate(direction.model_copy(update={
        "lifecycle_status": target,
        "approval_status": ApprovalStatus.APPROVED if human_approved else ApprovalStatus.NOT_REQUIRED,
        "signal_rb_review_id": signal_rb_review_id,
        "last_materially_updated_at": now or datetime.now(timezone.utc),
    }).model_dump(mode="python"))


def select_portfolio_research(
    workspace: TherapeuticFrontiersWorkspace,
    *,
    flagship_allocation: float = 0.7,
    now: datetime | None = None,
) -> ResearchDirection:
    """Select one direction without daily round-robin output or novelty preference."""

    if not 0 <= flagship_allocation <= 1:
        raise ValueError("flagship_allocation must be between zero and one")
    timestamp = now or datetime.now(timezone.utc)
    eligible = [x for x in workspace.research_directions if x.lifecycle_status not in {
        ResearchDirectionLifecycle.PARKED, ResearchDirectionLifecycle.REJECTED,
    }]
    if not eligible:
        raise ValueError("no eligible research direction")
    flagship = next(x for x in eligible if x.direction_id == FLAGSHIP_DIRECTION_ID)
    total = len(workspace.research_allocations)
    flagship_count = sum(x.selected_direction_id == FLAGSHIP_DIRECTION_ID for x in workspace.research_allocations)
    if total == 0 or flagship_count / total < flagship_allocation:
        return flagship
    last = workspace.research_allocations[-1] if workspace.research_allocations else None
    alternatives = [x for x in eligible if x.direction_id != FLAGSHIP_DIRECTION_ID]
    if last and last.cooldown_until and last.cooldown_until > timestamp:
        alternatives = [x for x in alternatives if x.direction_id != last.selected_direction_id] or alternatives
    return sorted(
        alternatives,
        key=lambda x: (
            x.lifecycle_status is not ResearchDirectionLifecycle.UNDER_INVESTIGATION,
            -len(x.supporting_source_ids),
            x.direction_id,
        ),
    )[0] if alternatives else flagship


def revise_knowledge_profile(
    profile: ScientificKnowledgeProfile,
    *,
    updated_understanding: str,
    source_ids: list[str],
    reason: str,
    now: datetime,
) -> ScientificKnowledgeProfile:
    """Append only a material, source-backed revision; identical input is a no-op."""

    if updated_understanding.strip() == profile.current_understanding.strip() and set(source_ids).issubset(profile.supporting_source_ids):
        return profile
    revision = KnowledgeRevision(
        revision_id=f"revision-{profile.profile_id}-{len(profile.revisions) + 1}",
        domain=profile.domain, previous_understanding=profile.current_understanding,
        updated_understanding=updated_understanding, reason=reason,
        source_ids=source_ids, material=True, revised_at=now,
    )
    return profile.model_copy(update={
        "current_understanding": updated_understanding,
        "supporting_source_ids": list(dict.fromkeys([*profile.supporting_source_ids, *source_ids])),
        "last_material_revision_at": now,
        "revisions": [*profile.revisions, revision],
    })


def _finding(fid: str, kind: KnowledgeStatementType, statement: str, sources: list[str],
             qualification: QualificationStatus, limitations: list[str] | None = None) -> KnowledgeFinding:
    return KnowledgeFinding(
        finding_id=fid, statement_type=kind, statement=statement,
        source_ids=sources, qualification_status=qualification,
        limitations=limitations or [],
    )


def _profile(domain: KnowledgeDomain, understanding: str, findings: list[KnowledgeFinding],
             supporting: list[str], limiting: list[str], uncertainty: list[str],
             implications: list[str], hypotheses: list[str], gaps: list[str], now: datetime,
             confidence: KnowledgeConfidence = KnowledgeConfidence.LOW) -> ScientificKnowledgeProfile:
    return ScientificKnowledgeProfile(
        profile_id=f"knowledge-sgl001-{domain.value}", program_id="SGL-001", domain=domain,
        current_understanding=understanding, findings=findings,
        supporting_source_ids=supporting, limiting_source_ids=limiting,
        confidence=confidence, qualification_status=QualificationStatus.EXPLORATORY,
        outstanding_uncertainties=uncertainty, related_hypothesis_ids=hypotheses,
        related_gap_ids=gaps, development_implications=implications,
        last_material_revision_at=now,
        revisions=[KnowledgeRevision(
            revision_id=f"revision-sgl001-{domain.value}-baseline", domain=domain,
            previous_understanding="No persistent domain synthesis was recorded.",
            updated_understanding=understanding,
            reason="Initial retrospective synthesis of existing canonical evidence, Atlas insights, hypotheses, and development gaps.",
            source_ids=list(dict.fromkeys(supporting + limiting)), material=True, revised_at=now,
        )],
    )


def _criteria(direction_id: str, *, assessed_at: datetime, evidence: list[str],
              supported: set[FrontierCriterion] = frozenset()) -> ComparativeFrontierAssessment:
    criteria = []
    for criterion in FrontierCriterion:
        has_support = criterion in supported
        criteria.append(FrontierCriterionAssessment(
            assessment_id=f"frontier-assessment-{direction_id}-{criterion.value}",
            direction_id=direction_id, criterion=criterion,
            assessment=QualitativeAssessment.EMERGING if has_support else QualitativeAssessment.UNKNOWN,
            confidence=KnowledgeConfidence.LOW if has_support else KnowledgeConfidence.UNKNOWN,
            rationale=(
                "Existing source records provide indirect, architecture-relevant context; no direction-specific SGL-001 result is recorded."
                if has_support else
                "The current repository does not contain enough direction-specific evidence for a comparative assessment."
            ),
            uncertainty="No comparative program experiment has been executed and no probability of success is inferred.",
            source_ids=evidence if has_support else [],
        ))
    return ComparativeFrontierAssessment(
        direction_id=direction_id, criteria=criteria,
        summary="Qualitative first pass only; unknowns are preserved and the direction is not ranked as a therapeutic program.",
        recommendation="Investigate the highest-decision-value unresolved question before changing portfolio status.",
        assessed_at=assessed_at,
    )


def initial_frontiers(root: Path, *, now: datetime | None = None) -> TherapeuticFrontiersWorkspace:
    timestamp = now or datetime.now(timezone.utc)
    scientific = SignalState.model_validate_json((root / "state/signal-state.json").read_text())
    atlas = MolecularAtlasWorkspace.model_validate_json((root / "state/molecular-atlas.json").read_text())
    strategy = ProductStrategyWorkspace.model_validate_json((root / "state/product-strategy.json").read_text())
    operations = DevelopmentOperationsState.model_validate_json((root / "state/development-operations.json").read_text())
    design = DesignLabWorkspace.model_validate_json((root / "state/design-lab.json").read_text())
    history = LiveRunHistory.model_validate_json((root / "state/live-runs.json").read_text())
    hypothesis_id = scientific.hypothesis.hypothesis_id
    gap_ids = [x.gap_id for x in operations.evidence_gaps]
    potency_gap = gap_ids[:1]
    atlas_3d = "atlas-source-6a876568ea4652b5" if any(x.source_id == "atlas-source-6a876568ea4652b5" for x in atlas.sources) else None
    atlas_review = "atlas-source-3a6e0fcc5da2f145" if any(x.source_id == "atlas-source-3a6e0fcc5da2f145" for x in atlas.sources) else None
    canonical = {x.evidence_id for x in scientific.evidence}
    ev_misev = [x for x in ["ev-misev2023-quality-framework"] if x in canonical]
    delivery_support = [x for x in ["ev-zhuang-2011-intranasal-exosome", "ev-kodali-2017-status-epilepticus", "ev-hermann-2023-neonatal-hi"] if x in canonical]
    delivery_limit = [x for x in ["ev-driedonks-2022-macaque-biodistribution"] if x in canonical]
    atlas_sources = [x for x in [atlas_3d, atlas_review] if x]

    profiles = [
        _profile(KnowledgeDomain.SOURCE_CELL,
            "Source-cell state and culture conditions are plausible determinants of secretome/EV composition, but SGL-001 has no program-specific source-cell comparison.",
            [_finding("finding-source-cell-atlas-3d", KnowledgeStatementType.EXTERNAL_FINDING,
                "An abstract-level external study associates 3D MSC culture with EV cargo remodeling; relevance to SGL-001 materials remains unverified.",
                [atlas_3d] if atlas_3d else [], QualificationStatus.RESEARCH_QUALIFIED,
                ["Abstract only; not a program experiment."]) ] if atlas_3d else [],
            atlas_sources[:1], [], ["Which donor, tissue source, passage state, and priming conditions produce reproducible relevant activity?"],
            ["Use source-cell variables as testable product-design factors, not established release criteria."], [hypothesis_id], potency_gap, timestamp),
        _profile(KnowledgeDomain.CARGO,
            "The active vesicular and soluble contributors have not been selected; current evidence does not establish a defined therapeutic cargo set.",
            [_finding("finding-cargo-unresolved", KnowledgeStatementType.UNRESOLVED_QUESTION,
                "It remains unresolved whether activity depends on EV-associated cargo, soluble factors, or a multi-component system.", [], QualificationStatus.UNRESOLVED)],
            [atlas_3d] if atlas_3d else [], [], ["Which measured cargo is causal, reproducible, and sufficient for the intended biology?"],
            ["Retain secretome and EV-enriched comparators until active contributors are experimentally discriminated."], [hypothesis_id], potency_gap, timestamp),
        _profile(KnowledgeDomain.MECHANISM,
            "Preclinical injury-model activity supports investigation of regenerative and anti-inflammatory signaling, but no SGL-001 mechanism is established.",
            [_finding("finding-mechanism-preclinical", KnowledgeStatementType.EXTERNAL_FINDING,
                "External rodent studies report biological effects after intranasal EV-related interventions in injury contexts.", delivery_support,
                QualificationStatus.CANONICAL_EVIDENCE, ["Injury models do not establish human cognition or aging efficacy."])],
            delivery_support, [], ["Which molecular interaction and cell response mediate a reproducible cognition-relevant effect?"],
            ["Mechanistic claims remain hypotheses until linked to a defined product and discriminating experiment."], [hypothesis_id], potency_gap, timestamp),
        _profile(KnowledgeDomain.POTENCY,
            "A mechanism-linked, product-specific potency assay and lot-comparability package remain absent.",
            [_finding("finding-potency-gap", KnowledgeStatementType.UNRESOLVED_QUESTION,
                "No recorded SGL-001 experimental dataset links identity attributes to reproducible biological activity across lots.", [], QualificationStatus.UNRESOLVED)],
            ev_misev, [], ["Which assay is sufficiently specific, reproducible, and linked to the intended product biology?"],
            ["Potency/identity evidence is the current blocking development dependency."], [hypothesis_id], potency_gap, timestamp),
        _profile(KnowledgeDomain.DELIVERY,
            "Rodent studies support intranasal investigation, while available macaque evidence limits confidence in reproducible intact-EV CNS exposure across species.",
            [_finding("finding-delivery-rodent", KnowledgeStatementType.EXTERNAL_FINDING,
                "Canonical external evidence supports intranasal biological activity or delivery observations in rodent contexts.", delivery_support,
                QualificationStatus.CANONICAL_EVIDENCE, ["Rodent observations do not establish human exposure or efficacy."]),
             _finding("finding-delivery-nhp", KnowledgeStatementType.EXTERNAL_FINDING,
                "A canonical macaque study reports limiting biodistribution observations relevant to cross-species translation.", delivery_limit,
                QualificationStatus.CANONICAL_EVIDENCE, ["The tested EV source, formulation, device, dose, and assays may differ from a future SGL-001 product."])],
            delivery_support, delivery_limit, ["Can a defined intranasal product achieve reproducible target-tissue exposure in an appropriate bridging model?"],
            ["Delivery claims require product-matched orthogonal exposure assays and cross-species controls."], [hypothesis_id], [], timestamp,
            KnowledgeConfidence.MODERATE),
        _profile(KnowledgeDomain.PRODUCT,
            "The intended product is cell-free and intranasal, but identity, fraction boundaries, formulation, stability, and manufacturing reproducibility are not fixed.",
            [_finding("finding-product-guidance", KnowledgeStatementType.EXTERNAL_FINDING,
                "Canonical EV guidance supports orthogonal characterization and transparent separation of vesicular and non-vesicular material.", ev_misev,
                QualificationStatus.CANONICAL_EVIDENCE)],
            ev_misev, [], ["What reproducible material definition preserves the relevant biological signal?"],
            ["Compare secretome-retaining and EV-enriched configurations before locking product architecture."], [hypothesis_id], potency_gap, timestamp),
        _profile(KnowledgeDomain.TRANSLATIONAL,
            "Current efficacy-related evidence is preclinical and dominated by injury models; relevance to brain aging, cognition, and humans remains unresolved.",
            [_finding("finding-translational-limits", KnowledgeStatementType.EXPLORATORY_INTERPRETATION,
                "The assembled evidence justifies further development research but not a claim of human efficacy or clinical readiness.",
                list(dict.fromkeys(delivery_support + delivery_limit)), QualificationStatus.EXPLORATORY)],
            delivery_support, delivery_limit, ["Which model and endpoints can bridge regenerative signaling to cognition/aging development decisions?"],
            ["Select models for decision value and translational relevance rather than positive-result likelihood."], [hypothesis_id], [], timestamp),
    ]
    all_profiles = [x.profile_id for x in profiles]
    direction_specs = [
        (FLAGSHIP_DIRECTION_ID, "Native MSC-derived secretome and extracellular vesicles", ResearchDirectionLifecycle.UNDER_INVESTIGATION,
         ["Multi-component regenerative and anti-inflammatory signaling"], ["Native secretome-retaining product", "EV-enriched comparator"],
         list(dict.fromkeys(delivery_support + ev_misev + atlas_sources)), delivery_limit, ["sgl001-architecture-a", "sgl001-architecture-b"]),
        ("frontier-primed-msc-secretome-ev", "Primed or conditioned MSC-derived secretome and EVs", ResearchDirectionLifecycle.UNDER_INVESTIGATION,
         ["Cell-state-dependent alteration of secreted factors and EV cargo"], ["Conditioned secretome", "Conditioned EV-enriched preparation"],
         [atlas_3d] if atlas_3d else [], [], []),
        ("frontier-engineered-ev", "Engineered extracellular vesicles", ResearchDirectionLifecycle.EXPLORATORY,
         ["Selected cargo loading and engineered targeting"], ["Engineered EV chassis"], [], [], ["sgl001-architecture-d"]),
        ("frontier-lipid-nanoparticle", "Lipid nanoparticles", ResearchDirectionLifecycle.EXPLORATORY,
         ["Defined molecular cargo delivery"], ["Intranasal lipid nanoparticle"], [], [], ["sgl001-architecture-c"]),
        ("frontier-non-lipid-delivery", "Non-lipid delivery systems", ResearchDirectionLifecycle.EXPLORATORY,
         ["Polymeric or peptide-mediated delivery of defined cargo"], ["Polymeric carrier", "Peptide-based carrier"], [], [], ["sgl001-architecture-e"]),
        ("frontier-defined-soluble-factors", "Defined soluble regenerative factors or molecular cargo", ResearchDirectionLifecycle.EXPLORATORY,
         ["Defined factor or cargo combinations intended to reproduce a measurable regenerative signal"], ["Carrier-free or separately selected delivery configuration"], [], [], []),
    ]
    directions = [ResearchDirection(
        direction_id=did, name=name,
        scientific_rationale="Explore this architecture against the shared brain-aging/cognitive-decline therapeutic objective without assuming interchangeability or efficacy.",
        mechanisms_and_cargo=mechanisms, delivery_configurations=delivery,
        supporting_source_ids=support, limiting_source_ids=limit,
        knowledge_profile_ids=all_profiles,
        unresolved_questions=["What active biology is reproducible?", "Can the product be defined and manufactured reproducibly?", "Can the intended route reach the relevant target tissue safely?"],
        development_opportunities=["Resolve one high-decision-value uncertainty using source-grounded research or a human-approved experiment."],
        manufacturing_considerations=["Identity, purity, stability, potency, scale and comparability remain architecture-specific."],
        translational_considerations=["Human relevance, safety and target-tissue exposure are not established."],
        lifecycle_status=status, linked_strategy_candidate_ids=links,
        last_materially_updated_at=timestamp,
    ) for did, name, status, mechanisms, delivery, support, limit, links in direction_specs]
    native_supported = {FrontierCriterion.BIOLOGICAL_RELEVANCE, FrontierCriterion.EVIDENCE_STRENGTH, FrontierCriterion.DELIVERY_FEASIBILITY, FrontierCriterion.PRODUCT_DEFINITION}
    primed_supported = {FrontierCriterion.BIOLOGICAL_RELEVANCE, FrontierCriterion.MECHANISTIC_CLARITY}
    assessments = [_criteria(
        item.direction_id, assessed_at=timestamp,
        evidence=list(dict.fromkeys(item.supporting_source_ids + item.limiting_source_ids)),
        supported=(native_supported if item.direction_id == FLAGSHIP_DIRECTION_ID else primed_supported if item.direction_id == "frontier-primed-msc-secretome-ev" else set()),
    ) for item in directions]
    events = [
        ScientificLearningEvent(
            event_id="learning-sgl001-cross-species-delivery-baseline", event_type=LearningEventType.UNDERSTANDING_CHALLENGED,
            what_changed="The retrospective baseline records both supportive rodent context and limiting macaque biodistribution evidence.",
            previous_understanding="Intranasal EV delivery was represented mainly by supportive preclinical context.",
            updated_understanding="Cross-species intact-EV CNS exposure remains a material unresolved translational risk.",
            supporting_source_ids=list(dict.fromkeys(delivery_support + delivery_limit)),
            limitations=["This is a synthesis of external studies, not an SGL-001 experiment."], direction_id=FLAGSHIP_DIRECTION_ID,
            development_implication="Require product-matched exposure assays and bridging controls before increasing delivery confidence.",
            review_status=QualificationStatus.CANONICAL_EVIDENCE, approval_status=ApprovalStatus.NOT_REQUIRED,
            material=True, event_date=timestamp,
        ),
        ScientificLearningEvent(
            event_id="learning-sgl001-atlas-3d-culture-baseline", event_type=LearningEventType.FINDING_SYNTHESIZED,
            what_changed="An abstract-level Atlas source was synthesized as a research-qualified observation about 3D culture and EV cargo remodeling.",
            previous_understanding="No persistent source-grounded Atlas insight was connected to the source-cell/product question.",
            updated_understanding="3D culture is a research direction worth testing, but its relevance to SGL-001 materials remains unverified.",
            supporting_source_ids=[atlas_3d] if atlas_3d else [],
            limitations=["Abstract only; not canonical Evidence and not program-specific."], direction_id="frontier-primed-msc-secretome-ev",
            development_implication="Use as a targeted research lead, not a product-state mutation.",
            review_status=QualificationStatus.RESEARCH_QUALIFIED, approval_status=ApprovalStatus.NOT_REQUIRED,
            material=True, event_date=timestamp,
        ),
    ] if atlas_3d else []
    allocation = PortfolioResearchAllocation(
        allocation_id="allocation-sgl001-retrospective-baseline", selected_direction_id=FLAGSHIP_DIRECTION_ID,
        selected_question="What product-specific identity and potency evidence is required to compare native secretome-retaining and EV-enriched configurations?",
        rationale="The operator-selected flagship retains primary attention because its unresolved potency/identity dependency blocks interpretable product and delivery work.",
        related_gap_ids=potency_gap, selected_at=timestamp, cooldown_until=timestamp + timedelta(days=7),
    )
    workspace = TherapeuticFrontiersWorkspace(
        objective_id=OBJECTIVE_ID, operator_selected_flagship_program_id="SGL-001",
        retrospective_inventory=RetrospectiveInventorySummary(
            canonical_evidence_records=len(scientific.evidence),
            molecular_atlas_sources=len(atlas.sources),
            scientific_insights=len(atlas.scientific_insights),
            design_hypotheses=len(design.reviewed_hypotheses),
            proposed_experiments=len(design.proposed_experiments),
            executed_program_experiments=sum(x.execution_status == "performed" for x in design.proposed_experiments),
            signal_rb_reviews=len(history.runs),
            persistent_evidence_gaps=len(operations.evidence_gaps),
            product_strategy_candidates=len(strategy.candidates),
            synthesis_boundary="Literature, reviews, AI hypotheses and proposed experiments were inventoried separately; collection or proposal alone does not constitute program evidence or execution.",
        ),
        lifecycle_requirements=LIFECYCLE_REQUIREMENTS,
        knowledge_profiles=profiles, research_directions=directions,
        comparative_assessments=assessments, learning_events=events,
        research_allocations=[allocation], input_fingerprint=frontier_input_fingerprint(root),
        updated_at=timestamp,
    )
    validate_frontier_references(workspace, scientific, atlas, strategy, operations,
        design)
    return workspace


def validate_frontier_references(workspace: TherapeuticFrontiersWorkspace, scientific: SignalState,
                                 atlas: MolecularAtlasWorkspace, strategy: ProductStrategyWorkspace,
                                 operations: DevelopmentOperationsState, design: DesignLabWorkspace) -> None:
    sources = {x.evidence_id for x in scientific.evidence} | {x.source_id for x in atlas.sources} | {x.insight_id for x in atlas.scientific_insights}
    hypotheses = {scientific.hypothesis.hypothesis_id} | {x.hypothesis_id for x in design.reviewed_hypotheses}
    gaps = {x.gap_id for x in operations.evidence_gaps}
    candidates = {x.candidate_id for x in strategy.candidates}
    refs = set()
    for profile in workspace.knowledge_profiles:
        refs.update(profile.supporting_source_ids); refs.update(profile.limiting_source_ids)
        refs.update(x for finding in profile.findings for x in finding.source_ids)
        refs.update(x for revision in profile.revisions for x in revision.source_ids)
        if set(profile.related_hypothesis_ids) - hypotheses or set(profile.related_gap_ids) - gaps:
            raise ValueError("knowledge profile references unknown hypothesis or evidence gap")
    for direction in workspace.research_directions:
        refs.update(direction.supporting_source_ids); refs.update(direction.limiting_source_ids)
        if set(direction.linked_strategy_candidate_ids) - candidates:
            raise ValueError("research direction references unknown Product Strategy candidate")
    for assessment in workspace.comparative_assessments:
        refs.update(x for criterion in assessment.criteria for x in criterion.source_ids)
    for event in workspace.learning_events:
        refs.update(event.supporting_source_ids)
    if refs - sources:
        raise ValueError(f"therapeutic frontier references unknown sources: {sorted(refs - sources)}")


def export_frontiers(workspace: TherapeuticFrontiersWorkspace) -> PublicTherapeuticFrontiers:
    opportunities = [x.direction_id for x in workspace.research_directions if x.lifecycle_status in {
        ResearchDirectionLifecycle.UNDER_INVESTIGATION, ResearchDirectionLifecycle.RESEARCH_QUALIFIED,
        ResearchDirectionLifecycle.PRIORITIZED,
    }]
    pending = [
        "Whether any exploratory direction should be promoted into a formal therapeutic development program.",
        "Whether new evidence justifies changing the operator-selected SGL-001 flagship architecture.",
    ]
    return PublicTherapeuticFrontiers(
        therapeutic_objective_id=workspace.objective_id,
        operator_selected_flagship_program_id=workspace.operator_selected_flagship_program_id,
        retrospective_inventory=workspace.retrospective_inventory,
        lifecycle_requirements=workspace.lifecycle_requirements,
        knowledge_profiles=workspace.knowledge_profiles,
        research_directions=workspace.research_directions,
        comparative_assessments=workspace.comparative_assessments,
        emerging_opportunity_direction_ids=opportunities,
        material_learning_events=[x for x in workspace.learning_events if x.material],
        knowledge_revisions=[r for p in workspace.knowledge_profiles for r in p.revisions if r.material],
        pending_development_decisions=pending,
        current_research_priority=workspace.research_allocations[-1] if workspace.research_allocations else None,
        disclaimer="Research directions are exploratory, are not interchangeable, and are not approved therapeutic programs. Only human review may create a program or replace the operator-selected flagship.",
        updated_at=workspace.updated_at,
    )


def initialize_and_publish_frontiers(root: Path, *, now: datetime | None = None) -> TherapeuticFrontiersWorkspace:
    state_path = root / "state/therapeutic-frontiers.json"
    current_fingerprint = frontier_input_fingerprint(root)
    changed = True
    if state_path.exists():
        existing = TherapeuticFrontiersWorkspace.model_validate_json(state_path.read_text())
        changed = existing.input_fingerprint != current_fingerprint
        workspace = existing if not changed else initial_frontiers(root, now=now)
    else:
        workspace = initial_frontiers(root, now=now)
    if changed:
        publish_json(state_path, workspace)
    atlas_path = root / "state/molecular-atlas.json"
    atlas = MolecularAtlasWorkspace.model_validate_json(atlas_path.read_text())
    queries = [
        item.model_copy(update={
            "direction_id": FLAGSHIP_DIRECTION_ID,
            "research_question": "What product-specific identity and potency evidence can discriminate native secretome-retaining and EV-enriched configurations?",
        }) if item.gap_id == "gap-potency-identity-characterization" else item
        for item in atlas.targeted_queries
    ]
    publish_json(atlas_path, atlas.model_copy(update={"targeted_queries": queries, "updated_at": workspace.updated_at}))
    return workspace


def allocate_portfolio_research_if_due(
    root: Path,
    *,
    now: datetime | None = None,
    flagship_allocation: float = 0.7,
) -> TherapeuticFrontiersWorkspace | None:
    """Create at most one weekly portfolio allocation and one bounded query."""

    path = root / "state/therapeutic-frontiers.json"
    if not path.exists():
        return None
    timestamp = now or datetime.now(timezone.utc)
    workspace = TherapeuticFrontiersWorkspace.model_validate_json(path.read_text())
    last = workspace.research_allocations[-1] if workspace.research_allocations else None
    if last and last.cooldown_until and last.cooldown_until > timestamp:
        return workspace
    direction = select_portfolio_research(
        workspace, flagship_allocation=flagship_allocation, now=timestamp,
    )
    question = direction.unresolved_questions[0]
    allocation = PortfolioResearchAllocation(
        allocation_id=f"allocation-{timestamp:%Y%m%d}-{direction.direction_id}",
        selected_direction_id=direction.direction_id,
        selected_question=question,
        rationale="Selected after cooldown using portfolio coverage, current evidence availability, lifecycle state, and configured flagship allocation; novelty alone is not a selection factor.",
        related_gap_ids=["gap-potency-identity-characterization"] if direction.direction_id == FLAGSHIP_DIRECTION_ID else [],
        selected_at=timestamp, cooldown_until=timestamp + timedelta(days=7),
    )
    updated = workspace.model_copy(update={
        "research_allocations": [*workspace.research_allocations, allocation],
        "updated_at": timestamp,
    })
    updated = TherapeuticFrontiersWorkspace.model_validate(updated.model_dump(mode="python"))
    publish_json(path, updated)

    atlas_path = root / "state/molecular-atlas.json"
    atlas = MolecularAtlasWorkspace.model_validate_json(atlas_path.read_text())
    if not any(item.direction_id == direction.direction_id and item.status.value == "active" for item in atlas.targeted_queries):
        query = TargetedResearchQuery(
            query_id=f"atlas-query-{direction.direction_id}", program_id="SGL-001",
            direction_id=direction.direction_id, research_question=question,
            query=f"{direction.name} {question}",
            rationale="Direction-specific bounded retrieval for a recorded unresolved portfolio question.",
            created_at=timestamp, updated_at=timestamp,
        )
        publish_json(atlas_path, atlas.model_copy(update={
            "targeted_queries": [*atlas.targeted_queries, query], "updated_at": timestamp,
        }))
    return updated
