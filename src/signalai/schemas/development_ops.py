"""Persistent contracts for dependency-aware therapeutic-development operations."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import Field, model_validator

from signalai.schemas.live import AdvancementValue, MatterPriority
from signalai.schemas.models import Identifier, NonEmptyText, SignalModel, _require_timezone


class EvidenceGapResolutionType(StrEnum):
    LITERATURE_RESEARCH = "literature_research"
    PRODUCT_DOCUMENTATION = "product_documentation"
    MANUFACTURER_INFORMATION = "manufacturer_information"
    LABORATORY_EXPERIMENT = "laboratory_experiment"
    COLLABORATOR_INPUT = "collaborator_input"
    REGULATORY_RESEARCH = "regulatory_research"
    HUMAN_DECISION = "human_decision"


class EvidenceGapStatus(StrEnum):
    OPEN = "open"
    ACTIONABLE = "actionable"
    IN_PROGRESS = "in_progress"
    AWAITING_REVIEW = "awaiting_review"
    BLOCKED_ON_EXTERNAL_INPUT = "blocked_on_external_input"
    RESOLVED = "resolved"
    DEFERRED = "deferred"


class DevelopmentOwnerType(StrEnum):
    AI_RESEARCH = "ai_research"
    FOUNDER = "founder"
    MANUFACTURER = "manufacturer"
    RESEARCH_COLLABORATOR = "research_collaborator"
    LABORATORY = "laboratory"
    HUMAN_SCIENTIFIC_REVIEW = "human_scientific_review"


class DevelopmentActionType(StrEnum):
    REVIEW_READY_MATTER = "review_ready_matter"
    IDENTIFY_EVIDENCE_REQUIREMENTS = "identify_evidence_requirements"
    PREPARE_TARGETED_RESEARCH_TASK = "prepare_targeted_research_task"
    PREPARE_EXTERNAL_INFORMATION_REQUEST = "prepare_external_information_request"
    PREPARE_HUMAN_DECISION = "prepare_human_decision"
    ADVANCE_EXISTING_HYPOTHESIS = "advance_existing_hypothesis"
    NO_ACTIONABLE_WORK = "no_actionable_work"


class DevelopmentWorkStatus(StrEnum):
    OPEN = "open"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    AWAITING_EXTERNAL_INPUT = "awaiting_external_input"
    AWAITING_HUMAN_REVIEW = "awaiting_human_review"
    COMPLETED = "completed"
    DEFERRED = "deferred"


class DevelopmentCheckOutcome(StrEnum):
    OPERATIONAL_CHECK = "operational_check"
    RESEARCH_ACTIVITY = "research_activity"
    MATERIAL_SCIENTIFIC_DEVELOPMENT = "material_scientific_development"
    EXTERNAL_DEPENDENCY = "external_dependency"
    HUMAN_DECISION_REQUIRED = "human_decision_required"
    IDLE_AWAITING_INPUT = "idle_awaiting_input"


class EvidenceGap(SignalModel):
    gap_id: Identifier
    program_id: Identifier
    matter_id: Identifier
    description: NonEmptyText
    missing_information: list[NonEmptyText] = Field(min_length=1)
    resolution_type: EvidenceGapResolutionType
    priority: MatterPriority
    status: EvidenceGapStatus
    owner_type: DevelopmentOwnerType
    dependency_ids: list[Identifier] = Field(default_factory=list)
    candidate_evidence_ids: list[Identifier] = Field(default_factory=list)
    acceptance_criteria: list[NonEmptyText] = Field(min_length=1)
    created_at: datetime
    updated_at: datetime
    last_reviewed_at: datetime | None = None
    resolved_at: datetime | None = None
    originating_review_id: Identifier
    related_review_ids: list[Identifier] = Field(default_factory=list)
    dependency_fingerprint: NonEmptyText
    last_reviewed_dependency_fingerprint: NonEmptyText
    selection_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_gap(self):
        for name in ("created_at", "updated_at", "last_reviewed_at", "resolved_at"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _require_timezone(value, name))
        if self.resolved_at is not None and self.status is not EvidenceGapStatus.RESOLVED:
            raise ValueError("resolved_at is permitted only for resolved evidence gaps")
        if len(self.related_review_ids) != len(set(self.related_review_ids)):
            raise ValueError("evidence-gap review references must be unique")
        return self


class DevelopmentWorkItem(SignalModel):
    task_id: Identifier
    program_id: Identifier
    matter_id: Identifier | None = None
    gap_id: Identifier | None = None
    title: NonEmptyText
    action_type: DevelopmentActionType
    owner_type: DevelopmentOwnerType
    dependency_ids: list[Identifier] = Field(default_factory=list)
    expected_deliverable: NonEmptyText
    acceptance_criteria: list[NonEmptyText] = Field(min_length=1)
    status: DevelopmentWorkStatus
    priority: MatterPriority
    human_approval_required: bool = False
    source_references: list[Identifier] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_item(self):
        object.__setattr__(self, "created_at", _require_timezone(self.created_at, "created_at"))
        object.__setattr__(self, "updated_at", _require_timezone(self.updated_at, "updated_at"))
        if self.matter_id is None and self.gap_id is None:
            raise ValueError("work item must reference a matter or evidence gap")
        return self


class DevelopmentActionSelection(SignalModel):
    action_type: DevelopmentActionType
    reason: NonEmptyText
    matter_id: Identifier | None = None
    gap_id: Identifier | None = None
    task_id: Identifier | None = None


class DevelopmentCheck(SignalModel):
    check_id: Identifier
    program_id: Identifier
    checked_at: datetime
    action: DevelopmentActionSelection
    outcome: DevelopmentCheckOutcome
    summary: NonEmptyText
    material_change: bool = False
    live_run_id: Identifier | None = None

    @model_validator(mode="after")
    def validate_check(self):
        object.__setattr__(self, "checked_at", _require_timezone(self.checked_at, "checked_at"))
        return self


class DevelopmentSchedulingPolicy(SignalModel):
    hypothesis_generation: str = "on_demand"
    clinical_simulation: str = "on_demand"
    daily_check_enabled: bool = True


class DevelopmentOperationsState(SignalModel):
    program_id: Identifier
    version: str = "1.0"
    updated_at: datetime
    evidence_gaps: list[EvidenceGap] = Field(default_factory=list)
    work_items: list[DevelopmentWorkItem] = Field(default_factory=list)
    recent_checks: list[DevelopmentCheck] = Field(default_factory=list)
    policy: DevelopmentSchedulingPolicy = Field(default_factory=DevelopmentSchedulingPolicy)

    @model_validator(mode="after")
    def validate_state(self):
        object.__setattr__(self, "updated_at", _require_timezone(self.updated_at, "updated_at"))
        for name, records, attr in (
            ("evidence gaps", self.evidence_gaps, "gap_id"),
            ("work items", self.work_items, "task_id"),
            ("development checks", self.recent_checks, "check_id"),
        ):
            ids = [getattr(item, attr) for item in records]
            if len(ids) != len(set(ids)):
                raise ValueError(f"development operations contains duplicate {name}")
        gaps = {item.gap_id for item in self.evidence_gaps}
        if any(item.gap_id and item.gap_id not in gaps for item in self.work_items):
            raise ValueError("work item references unknown evidence gap")
        return self


class PublicDevelopmentAction(SignalModel):
    action_type: DevelopmentActionType = Field(alias="actionType")
    title: NonEmptyText
    status: str
    owner_type: DevelopmentOwnerType = Field(alias="ownerType")


class PublicDevelopmentOperations(SignalModel):
    current_development_focus: str | None = Field(default=None, alias="currentDevelopmentFocus")
    actionable_work_count: int = Field(ge=0, alias="actionableWorkCount")
    unresolved_evidence_gap_count: int = Field(ge=0, alias="unresolvedEvidenceGapCount")
    blocked_matter_count: int = Field(ge=0, alias="blockedMatterCount")
    human_decisions_awaiting_review: int = Field(ge=0, alias="humanDecisionsAwaitingReview")
    latest_material_development_event: DevelopmentCheck | None = Field(default=None, alias="latestMaterialDevelopmentEvent")
    latest_autonomous_check: DevelopmentCheck | None = Field(default=None, alias="latestAutonomousCheck")
    recent_meaningful_actions: list[PublicDevelopmentAction] = Field(default_factory=list, alias="recentMeaningfulActions")
    simulation_status: str = Field(alias="simulationStatus")
    hypothesis_generation_status: str = Field(alias="hypothesisGenerationStatus")
