"""Persistent, evidence-bounded therapeutic frontier and learning contracts."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import Field, model_validator

from signalai.schemas.models import ApprovalStatus, Identifier, NonEmptyText, SignalModel, _require_timezone


class KnowledgeDomain(StrEnum):
    SOURCE_CELL = "source_cell_biology_and_priming"
    CARGO = "vesicular_and_soluble_cargo"
    MECHANISM = "mechanism_of_action"
    POTENCY = "potency_and_biological_activity"
    DELIVERY = "intranasal_delivery_and_cns_exposure"
    PRODUCT = "product_definition_and_manufacturing"
    TRANSLATIONAL = "translational_research"


class KnowledgeStatementType(StrEnum):
    EXTERNAL_FINDING = "established_external_research_finding"
    EXPLORATORY_INTERPRETATION = "exploratory_interpretation"
    AI_HYPOTHESIS = "ai_generated_hypothesis"
    PROGRAM_EXPERIMENT = "program_specific_experimental_evidence"
    UNRESOLVED_QUESTION = "unresolved_scientific_question"
    PROPOSED_ACTION = "proposed_development_action"


class KnowledgeConfidence(StrEnum):
    UNKNOWN = "unknown"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class QualificationStatus(StrEnum):
    CANONICAL_EVIDENCE = "human_approved_canonical_evidence"
    RESEARCH_QUALIFIED = "research_qualified"
    EXPLORATORY = "exploratory"
    UNRESOLVED = "unresolved"


class KnowledgeFinding(SignalModel):
    finding_id: Identifier
    statement_type: KnowledgeStatementType
    statement: NonEmptyText
    source_ids: list[Identifier] = Field(default_factory=list)
    limitations: list[NonEmptyText] = Field(default_factory=list)
    qualification_status: QualificationStatus

    @model_validator(mode="after")
    def require_sources_for_findings(self):
        if self.statement_type in {KnowledgeStatementType.EXTERNAL_FINDING, KnowledgeStatementType.PROGRAM_EXPERIMENT} and not self.source_ids:
            raise ValueError("evidence statements require source references")
        return self


class KnowledgeRevision(SignalModel):
    revision_id: Identifier
    domain: KnowledgeDomain
    previous_understanding: NonEmptyText
    updated_understanding: NonEmptyText
    reason: NonEmptyText
    source_ids: list[Identifier] = Field(default_factory=list)
    material: bool
    revised_at: datetime

    @model_validator(mode="after")
    def validate_time(self):
        object.__setattr__(self, "revised_at", _require_timezone(self.revised_at, "revised_at"))
        return self


class ScientificKnowledgeProfile(SignalModel):
    profile_id: Identifier
    program_id: Identifier
    domain: KnowledgeDomain
    current_understanding: NonEmptyText
    findings: list[KnowledgeFinding] = Field(default_factory=list)
    supporting_source_ids: list[Identifier] = Field(default_factory=list)
    limiting_source_ids: list[Identifier] = Field(default_factory=list)
    confidence: KnowledgeConfidence
    qualification_status: QualificationStatus
    outstanding_uncertainties: list[NonEmptyText]
    related_hypothesis_ids: list[Identifier] = Field(default_factory=list)
    related_gap_ids: list[Identifier] = Field(default_factory=list)
    development_implications: list[NonEmptyText] = Field(default_factory=list)
    last_material_revision_at: datetime
    revisions: list[KnowledgeRevision] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_profile(self):
        object.__setattr__(self, "last_material_revision_at", _require_timezone(self.last_material_revision_at, "last_material_revision_at"))
        if any(item.domain is not self.domain for item in self.revisions):
            raise ValueError("knowledge revision domain mismatch")
        return self


class ResearchDirectionLifecycle(StrEnum):
    EXPLORATORY = "exploratory"
    UNDER_INVESTIGATION = "under_investigation"
    RESEARCH_QUALIFIED = "research_qualified"
    PRIORITIZED = "prioritized"
    LEAD_RECOMMENDATION = "lead_recommendation"
    PARKED = "parked"
    REJECTED = "rejected"
    HUMAN_APPROVED_PROGRAM = "human_approved_development_program"


class ResearchDirection(SignalModel):
    direction_id: Identifier
    name: NonEmptyText
    scientific_rationale: NonEmptyText
    mechanisms_and_cargo: list[NonEmptyText]
    delivery_configurations: list[NonEmptyText]
    supporting_source_ids: list[Identifier] = Field(default_factory=list)
    limiting_source_ids: list[Identifier] = Field(default_factory=list)
    knowledge_profile_ids: list[Identifier] = Field(default_factory=list)
    unresolved_questions: list[NonEmptyText]
    development_opportunities: list[NonEmptyText] = Field(default_factory=list)
    manufacturing_considerations: list[NonEmptyText]
    translational_considerations: list[NonEmptyText]
    lifecycle_status: ResearchDirectionLifecycle
    linked_strategy_candidate_ids: list[Identifier] = Field(default_factory=list)
    signal_rb_review_id: Identifier | None = None
    approval_status: ApprovalStatus = ApprovalStatus.NOT_REQUIRED
    last_materially_updated_at: datetime

    @model_validator(mode="after")
    def validate_direction(self):
        object.__setattr__(self, "last_materially_updated_at", _require_timezone(self.last_materially_updated_at, "last_materially_updated_at"))
        consequential = {ResearchDirectionLifecycle.LEAD_RECOMMENDATION, ResearchDirectionLifecycle.HUMAN_APPROVED_PROGRAM}
        if self.lifecycle_status in consequential and (
            self.approval_status is not ApprovalStatus.APPROVED or self.signal_rb_review_id is None
        ):
            raise ValueError("lead or formal-program lifecycle states require SignalRB review and human approval")
        return self


class FrontierCriterion(StrEnum):
    BIOLOGICAL_RELEVANCE = "biological_relevance"
    MECHANISTIC_CLARITY = "mechanistic_clarity"
    EVIDENCE_STRENGTH = "evidence_strength"
    CARGO_SUITABILITY = "cargo_suitability"
    DELIVERY_FEASIBILITY = "delivery_feasibility"
    PRODUCT_DEFINITION = "product_definition"
    MANUFACTURING_REPRODUCIBILITY = "manufacturing_reproducibility"
    SAFETY_EVIDENCE = "safety_evidence"
    TRANSLATIONAL_READINESS = "translational_readiness"
    POTENTIAL_DIFFERENTIATION = "potential_differentiation"


class QualitativeAssessment(StrEnum):
    UNKNOWN = "unknown"
    LIMITED = "limited"
    EMERGING = "emerging"
    MODERATE = "moderate"
    STRONG = "strong"


class FrontierCriterionAssessment(SignalModel):
    assessment_id: Identifier
    direction_id: Identifier
    criterion: FrontierCriterion
    assessment: QualitativeAssessment
    confidence: KnowledgeConfidence
    rationale: NonEmptyText
    uncertainty: NonEmptyText
    source_ids: list[Identifier] = Field(default_factory=list)


class ComparativeFrontierAssessment(SignalModel):
    direction_id: Identifier
    criteria: list[FrontierCriterionAssessment]
    summary: NonEmptyText
    recommendation: NonEmptyText
    human_review_required: bool = True
    signal_rb_review_id: Identifier | None = None
    assessed_at: datetime

    @model_validator(mode="after")
    def validate_assessment(self):
        object.__setattr__(self, "assessed_at", _require_timezone(self.assessed_at, "assessed_at"))
        dimensions = [item.criterion for item in self.criteria]
        if set(dimensions) != set(FrontierCriterion) or len(dimensions) != len(set(dimensions)):
            raise ValueError("frontier assessment requires every qualitative criterion exactly once")
        if any(item.direction_id != self.direction_id for item in self.criteria):
            raise ValueError("frontier criterion direction mismatch")
        return self


class LearningEventType(StrEnum):
    NEW_LITERATURE = "relevant_new_literature_acquired"
    FINDING_SYNTHESIZED = "scientific_finding_synthesized"
    UNDERSTANDING_STRENGTHENED = "existing_understanding_strengthened"
    UNDERSTANDING_CHALLENGED = "existing_understanding_challenged"
    UNCERTAINTY_CLARIFIED = "scientific_uncertainty_clarified"
    HYPOTHESIS_REVISED = "hypothesis_revised"
    ARCHITECTURE_REASSESSED = "therapeutic_architecture_reassessed"
    PRIORITY_CHANGED = "research_priority_changed"
    EXPERIMENT_PROPOSED = "external_experiment_proposed"
    NO_MATERIAL_LEARNING = "no_material_learning"


class ScientificLearningEvent(SignalModel):
    event_id: Identifier
    event_type: LearningEventType
    what_changed: NonEmptyText
    previous_understanding: NonEmptyText
    updated_understanding: NonEmptyText
    supporting_source_ids: list[Identifier] = Field(default_factory=list)
    limitations: list[NonEmptyText]
    direction_id: Identifier | None = None
    development_implication: NonEmptyText
    review_status: QualificationStatus
    approval_status: ApprovalStatus
    signal_rb_review_id: Identifier | None = None
    material: bool
    event_date: datetime

    @model_validator(mode="after")
    def validate_event(self):
        object.__setattr__(self, "event_date", _require_timezone(self.event_date, "event_date"))
        if self.event_type is LearningEventType.NO_MATERIAL_LEARNING and self.material:
            raise ValueError("no-material-learning event cannot be material")
        return self


class PortfolioResearchAllocation(SignalModel):
    allocation_id: Identifier
    selected_direction_id: Identifier
    selected_question: NonEmptyText
    rationale: NonEmptyText
    related_gap_ids: list[Identifier] = Field(default_factory=list)
    selected_at: datetime
    cooldown_until: datetime | None = None

    @model_validator(mode="after")
    def validate_time(self):
        object.__setattr__(self, "selected_at", _require_timezone(self.selected_at, "selected_at"))
        if self.cooldown_until is not None:
            object.__setattr__(self, "cooldown_until", _require_timezone(self.cooldown_until, "cooldown_until"))
        return self


class RetrospectiveInventorySummary(SignalModel):
    canonical_evidence_records: int = Field(ge=0)
    molecular_atlas_sources: int = Field(ge=0)
    scientific_insights: int = Field(ge=0)
    design_hypotheses: int = Field(ge=0)
    proposed_experiments: int = Field(ge=0)
    executed_program_experiments: int = Field(ge=0)
    signal_rb_reviews: int = Field(ge=0)
    persistent_evidence_gaps: int = Field(ge=0)
    product_strategy_candidates: int = Field(ge=0)
    synthesis_boundary: NonEmptyText


class TherapeuticFrontiersWorkspace(SignalModel):
    schema_version: str = "1.0"
    objective_id: Identifier
    operator_selected_flagship_program_id: Identifier
    retrospective_inventory: RetrospectiveInventorySummary
    lifecycle_requirements: dict[ResearchDirectionLifecycle, list[NonEmptyText]]
    knowledge_profiles: list[ScientificKnowledgeProfile]
    research_directions: list[ResearchDirection]
    comparative_assessments: list[ComparativeFrontierAssessment]
    learning_events: list[ScientificLearningEvent] = Field(default_factory=list)
    research_allocations: list[PortfolioResearchAllocation] = Field(default_factory=list)
    input_fingerprint: NonEmptyText = "legacy-unfingerprinted"
    updated_at: datetime

    @model_validator(mode="after")
    def validate_workspace(self):
        object.__setattr__(self, "updated_at", _require_timezone(self.updated_at, "updated_at"))
        for label, values in {
            "profile": [x.profile_id for x in self.knowledge_profiles],
            "direction": [x.direction_id for x in self.research_directions],
            "event": [x.event_id for x in self.learning_events],
            "allocation": [x.allocation_id for x in self.research_allocations],
        }.items():
            if len(values) != len(set(values)):
                raise ValueError(f"duplicate {label} ID")
        profile_ids = {x.profile_id for x in self.knowledge_profiles}
        direction_ids = {x.direction_id for x in self.research_directions}
        if any(set(x.knowledge_profile_ids) - profile_ids for x in self.research_directions):
            raise ValueError("research direction references unknown knowledge profile")
        if {x.direction_id for x in self.comparative_assessments} != direction_ids:
            raise ValueError("every research direction requires one comparative assessment")
        if any(x.direction_id and x.direction_id not in direction_ids for x in self.learning_events):
            raise ValueError("learning event references unknown research direction")
        if set(self.lifecycle_requirements) != set(ResearchDirectionLifecycle):
            raise ValueError("lifecycle requirements must define every research state")
        return self


class PublicTherapeuticFrontiers(SignalModel):
    therapeutic_objective_id: Identifier
    operator_selected_flagship_program_id: Identifier
    retrospective_inventory: RetrospectiveInventorySummary
    lifecycle_requirements: dict[ResearchDirectionLifecycle, list[NonEmptyText]]
    knowledge_profiles: list[ScientificKnowledgeProfile]
    research_directions: list[ResearchDirection]
    comparative_assessments: list[ComparativeFrontierAssessment]
    emerging_opportunity_direction_ids: list[Identifier]
    material_learning_events: list[ScientificLearningEvent]
    knowledge_revisions: list[KnowledgeRevision]
    pending_development_decisions: list[NonEmptyText]
    current_research_priority: PortfolioResearchAllocation | None = None
    disclaimer: NonEmptyText
    updated_at: datetime

    @model_validator(mode="after")
    def validate_time(self):
        object.__setattr__(self, "updated_at", _require_timezone(self.updated_at, "updated_at"))
        return self
