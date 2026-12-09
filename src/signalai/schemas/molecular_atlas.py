"""Governed molecular-atlas contracts for public omics and literature discovery."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import Field, HttpUrl, model_validator

from signalai.schemas.models import Identifier, NonEmptyText, SignalModel, _require_timezone


class AtlasLayer(StrEnum):
    CELL_SOURCE = "cell_source"
    MANUFACTURING_PROCESS = "manufacturing_process"
    SURFACE_CHEMISTRY = "surface_chemistry"
    RNA_CARGO = "rna_cargo"
    PROTEIN_CARGO = "protein_cargo"
    LIPID_AND_METABOLITE_CARGO = "lipid_and_metabolite_cargo"
    SOLUBLE_SECRETOME = "soluble_secretome"
    FUNCTIONAL_POTENCY = "functional_potency"
    PRODUCT_SIGNATURE = "product_signature"


class AtlasSourceKind(StrEnum):
    PAPER = "paper"
    PUBLIC_OMICS_DATASET = "public_omics_dataset"
    CONTRIBUTED_DATASET = "contributed_dataset"


class AtlasReviewStatus(StrEnum):
    DISCOVERED = "discovered"
    TRIAGE_REQUIRED = "triage_required"
    ELIGIBLE_FOR_REVIEW = "eligible_for_review"
    REVIEWED = "reviewed"
    REJECTED = "rejected"


class AtlasCoverage(StrEnum):
    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class AtlasAccessLevel(StrEnum):
    METADATA_ONLY = "metadata_only"
    ABSTRACT = "abstract"
    FULL_TEXT = "full_text"
    DATASET_DESCRIPTION = "dataset_description"


class ScientificDomain(StrEnum):
    SOURCE_CELL_BIOLOGY = "source_cell_biology"
    CELL_STATE_OPTIMIZATION = "cell_state_optimization_and_priming"
    SECRETOME_BIOLOGY = "secretome_biology"
    EXTRACELLULAR_VESICLE_CARGO = "extracellular_vesicle_cargo"
    MECHANISM_OF_ACTION = "mechanism_of_action"
    PRODUCT_IDENTITY = "product_identity"
    POTENCY = "potency"
    MANUFACTURING = "manufacturing"
    FORMULATION_DELIVERY = "formulation_and_delivery"
    NEUROREGENERATION = "neuroregeneration"
    BRAIN_AGING = "brain_aging"
    TRANSLATIONAL_EVIDENCE = "translational_evidence"
    CLINICAL_MEASUREMENT = "clinical_measurement"


class EvidenceQualificationStatus(StrEnum):
    DISCOVERED_LITERATURE = "discovered_literature"
    SCREENED_RESEARCH_CANDIDATE = "screened_research_candidate"
    RESEARCH_QUALIFIED = "research_qualified"
    HUMAN_APPROVED_CANONICAL_EVIDENCE = "human_approved_canonical_evidence"
    REJECTED = "rejected"


class InsightConfidence(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class InsightReviewStatus(StrEnum):
    RESEARCH_QUALIFIED = "research_qualified"
    AWAITING_HUMAN_REVIEW = "awaiting_human_review"
    HUMAN_REVIEWED = "human_reviewed"
    REJECTED = "rejected"


class InsightRevisionType(StrEnum):
    NEW_INSIGHT = "new_insight"
    STRENGTHENED = "strengthened_insight"
    CONTRADICTORY_EVIDENCE = "contradictory_evidence"
    CHANGED_IMPLICATION = "changed_development_implication"
    NO_MATERIAL_LEARNING = "no_material_learning"


class KnowledgeNodeType(StrEnum):
    LITERATURE = "literature"
    SCIENTIFIC_INSIGHT = "scientific_insight"
    HYPOTHESIS = "hypothesis"
    EVIDENCE_GAP = "evidence_gap"
    DEVELOPMENT_ACTION = "development_action"


class TargetedQueryStatus(StrEnum):
    ACTIVE = "active"
    SATISFIED = "satisfied"
    DEFERRED = "deferred"


class AtlasReviewPackage(SignalModel):
    package_id: Identifier
    source_id: Identifier
    relevance_summary: NonEmptyText
    access_level: AtlasAccessLevel
    source_locator: NonEmptyText
    source_excerpt: NonEmptyText
    extracted_layers: list[AtlasLayer]
    limitations: list[NonEmptyText]
    ready_for_human_review: bool
    processed_at: datetime

    @model_validator(mode="after")
    def validate_package(self):
        object.__setattr__(self, "processed_at", _require_timezone(self.processed_at, "processed_at"))
        if self.ready_for_human_review and not self.extracted_layers:
            raise ValueError("a review-ready package must identify at least one Atlas layer")
        return self


class MolecularAtlasSource(SignalModel):
    source_id: Identifier
    source_name: NonEmptyText
    source_kind: AtlasSourceKind
    record_id: NonEmptyText
    title: NonEmptyText
    source_url: HttpUrl
    publication_date: str | None = None
    authors: list[str] = Field(default_factory=list)
    journal: str | None = None
    doi: str | None = None
    pmid: str | None = None
    dataset_accession: str | None = None
    layers: list[AtlasLayer] = Field(default_factory=list)
    search_query: NonEmptyText
    discovered_at: datetime
    review_status: AtlasReviewStatus = AtlasReviewStatus.DISCOVERED
    provenance_note: NonEmptyText
    data_use_note: NonEmptyText
    review_package: AtlasReviewPackage | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None

    @model_validator(mode="after")
    def validate_source(self):
        object.__setattr__(self, "discovered_at", _require_timezone(self.discovered_at, "discovered_at"))
        if self.source_kind is AtlasSourceKind.CONTRIBUTED_DATASET:
            raise ValueError("researcher contributions must never be created by internet discovery")
        if self.review_package and self.review_package.source_id != self.source_id:
            raise ValueError("review package must belong to its source")
        if self.approved_at is not None:
            object.__setattr__(self, "approved_at", _require_timezone(self.approved_at, "approved_at"))
        if self.review_status is AtlasReviewStatus.REVIEWED:
            if not self.review_package or not self.review_package.ready_for_human_review:
                raise ValueError("reviewed source requires a review-ready package")
            if not self.approved_by or self.approved_at is None:
                raise ValueError("reviewed source requires human approval provenance")
        elif self.approved_by is not None or self.approved_at is not None:
            raise ValueError("approval provenance is only valid for reviewed sources")
        return self


class SupportingObservation(SignalModel):
    source_id: Identifier
    source_locator: NonEmptyText
    source_passage: NonEmptyText
    access_level: AtlasAccessLevel


class ScientificInsight(SignalModel):
    insight_id: Identifier
    title: NonEmptyText
    scientific_domain: ScientificDomain
    concise_finding: NonEmptyText
    source_ids: list[Identifier] = Field(min_length=1)
    supporting_observations: list[SupportingObservation] = Field(min_length=1)
    limitations: list[NonEmptyText] = Field(min_length=1)
    confidence: InsightConfidence
    relevance_to_program: NonEmptyText
    related_matter_ids: list[Identifier] = Field(default_factory=list)
    related_gap_ids: list[Identifier] = Field(default_factory=list)
    related_hypothesis_ids: list[Identifier] = Field(default_factory=list)
    potential_development_implication: NonEmptyText
    review_status: InsightReviewStatus
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_insight(self):
        object.__setattr__(self, "created_at", _require_timezone(self.created_at, "created_at"))
        object.__setattr__(self, "updated_at", _require_timezone(self.updated_at, "updated_at"))
        observed = {item.source_id for item in self.supporting_observations}
        if set(self.source_ids) != observed:
            raise ValueError("every insight source requires a source-grounded observation")
        if len(self.source_ids) != len(set(self.source_ids)):
            raise ValueError("insight source IDs must be unique")
        return self


class InsightRevision(SignalModel):
    revision_id: Identifier
    insight_id: Identifier
    revision_type: InsightRevisionType
    summary: NonEmptyText
    source_ids: list[Identifier]
    created_at: datetime

    @model_validator(mode="after")
    def validate_revision(self):
        object.__setattr__(self, "created_at", _require_timezone(self.created_at, "created_at"))
        return self


class KnowledgeRelationship(SignalModel):
    relationship_id: Identifier
    source_type: KnowledgeNodeType
    source_id: Identifier
    target_type: KnowledgeNodeType
    target_id: Identifier
    relationship: NonEmptyText
    rationale: NonEmptyText
    source_ids: list[Identifier] = Field(default_factory=list)


class TargetedResearchQuery(SignalModel):
    query_id: Identifier
    program_id: Identifier
    matter_id: Identifier | None = None
    gap_id: Identifier | None = None
    direction_id: Identifier | None = None
    research_question: str | None = None
    query: NonEmptyText
    rationale: NonEmptyText
    status: TargetedQueryStatus = TargetedQueryStatus.ACTIVE
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_query(self):
        object.__setattr__(self, "created_at", _require_timezone(self.created_at, "created_at"))
        object.__setattr__(self, "updated_at", _require_timezone(self.updated_at, "updated_at"))
        return self


class AtlasCoverageItem(SignalModel):
    layer: AtlasLayer
    label: NonEmptyText
    coverage: AtlasCoverage
    main_gap: NonEmptyText
    reviewed_source_count: int = Field(default=0, ge=0)
    candidate_source_count: int = Field(default=0, ge=0)


class MolecularAtlasWorkspace(SignalModel):
    schema_version: NonEmptyText = "1.0"
    atlas_id: Identifier = "sgl001-molecular-atlas"
    program_id: Identifier = "SGL-001"
    sources: list[MolecularAtlasSource] = Field(default_factory=list)
    coverage: list[AtlasCoverageItem]
    search_queries: list[NonEmptyText]
    last_discovery_at: datetime | None = None
    last_processing_at: datetime | None = None
    discovery_errors: list[NonEmptyText] = Field(default_factory=list)
    processing_errors: list[NonEmptyText] = Field(default_factory=list)
    scientific_insights: list[ScientificInsight] = Field(default_factory=list)
    insight_revisions: list[InsightRevision] = Field(default_factory=list)
    knowledge_relationships: list[KnowledgeRelationship] = Field(default_factory=list)
    targeted_queries: list[TargetedResearchQuery] = Field(default_factory=list)
    updated_at: datetime

    @model_validator(mode="after")
    def validate_workspace(self):
        object.__setattr__(self, "updated_at", _require_timezone(self.updated_at, "updated_at"))
        if self.last_discovery_at is not None:
            object.__setattr__(self, "last_discovery_at", _require_timezone(self.last_discovery_at, "last_discovery_at"))
        if self.last_processing_at is not None:
            object.__setattr__(self, "last_processing_at", _require_timezone(self.last_processing_at, "last_processing_at"))
        if self.program_id != "SGL-001":
            raise ValueError("the molecular atlas must describe SGL-001")
        ids = [item.source_id for item in self.sources]
        if len(ids) != len(set(ids)):
            raise ValueError("molecular-atlas source IDs must be unique")
        if [item.layer for item in self.coverage] != list(AtlasLayer):
            raise ValueError("molecular-atlas coverage must contain every layer in display order")
        source_ids = set(ids)
        insight_ids = {item.insight_id for item in self.scientific_insights}
        if len(insight_ids) != len(self.scientific_insights):
            raise ValueError("scientific insight IDs must be unique")
        if any(set(item.source_ids) - source_ids for item in self.scientific_insights):
            raise ValueError("scientific insight references unknown Atlas sources")
        if any(item.insight_id not in insight_ids for item in self.insight_revisions):
            raise ValueError("insight revision references an unknown insight")
        relation_ids = [item.relationship_id for item in self.knowledge_relationships]
        if len(relation_ids) != len(set(relation_ids)):
            raise ValueError("knowledge relationship IDs must be unique")
        query_ids = [item.query_id for item in self.targeted_queries]
        if len(query_ids) != len(set(query_ids)):
            raise ValueError("targeted query IDs must be unique")
        return self


class AtlasContributionField(SignalModel):
    field_id: Identifier
    label: NonEmptyText
    required: bool
    help_text: NonEmptyText


class PublicAtlasDiscovery(SignalModel):
    source_id: Identifier
    source_name: NonEmptyText
    source_kind: AtlasSourceKind
    record_id: NonEmptyText
    title: NonEmptyText
    source_url: HttpUrl
    publication_date: str | None = None
    dataset_accession: str | None = None
    layers: list[AtlasLayer]
    review_status: AtlasReviewStatus
    relevance_summary: str | None = None
    access_level: AtlasAccessLevel | None = None
    processed_at: datetime | None = None


class PublicAtlasCandidateRecord(SignalModel):
    """Sanitized, allow-listed candidate metadata for the public Atlas pipeline."""

    source_id: Identifier
    source_name: NonEmptyText
    source_kind: AtlasSourceKind
    record_id: NonEmptyText
    title: NonEmptyText
    source_url: HttpUrl
    publication_date: str | None = None
    dataset_accession: str | None = None
    layers: list[AtlasLayer]
    review_status: AtlasReviewStatus
    relevance_summary: str | None = None
    access_level: AtlasAccessLevel | None = None
    discovered_at: datetime
    processed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_timestamps(self):
        object.__setattr__(self, "discovered_at", _require_timezone(self.discovered_at, "discovered_at"))
        if self.processed_at is not None:
            object.__setattr__(self, "processed_at", _require_timezone(self.processed_at, "processed_at"))
        return self


class PublicScientificDiscovery(SignalModel):
    source_id: Identifier
    title: NonEmptyText
    authors: list[str] = Field(default_factory=list)
    journal: str | None = None
    publication_date: str | None = None
    discovery_date: datetime
    doi: str | None = None
    pmid: str | None = None
    persistent_identifier: NonEmptyText
    source_url: HttpUrl
    scientific_domains: list[ScientificDomain] = Field(default_factory=list)
    screening_status: AtlasReviewStatus
    concise_source_grounded_finding: str | None = None
    program_relevance: str | None = None
    evidence_qualification_status: EvidenceQualificationStatus
    access_level: AtlasAccessLevel | None = None

    @model_validator(mode="after")
    def validate_discovery(self):
        object.__setattr__(self, "discovery_date", _require_timezone(self.discovery_date, "discovery_date"))
        if self.access_level is AtlasAccessLevel.METADATA_ONLY and self.concise_source_grounded_finding:
            raise ValueError("metadata-only records cannot publish a scientific finding")
        return self


class PublicScientificInsight(SignalModel):
    insight_id: Identifier
    title: NonEmptyText
    scientific_domain: ScientificDomain
    concise_finding: NonEmptyText
    source_ids: list[Identifier]
    limitations: list[NonEmptyText]
    confidence: InsightConfidence
    relevance_to_program: NonEmptyText
    related_matter_ids: list[Identifier]
    related_gap_ids: list[Identifier]
    related_hypothesis_ids: list[Identifier]
    potential_development_implication: NonEmptyText
    review_status: InsightReviewStatus
    created_at: datetime
    updated_at: datetime


class PublicScientificIntelligence(SignalModel):
    total_discovered_sources: int = Field(ge=0)
    new_discoveries_over_time: dict[str, int]
    screening_status_counts: dict[str, int]
    source_counts_by_scientific_domain: dict[str, int]
    discovery_records: list[PublicScientificDiscovery]
    latest_discoveries: list[PublicScientificDiscovery]
    scientific_insights: list[PublicScientificInsight]
    insight_revision_history: list[InsightRevision]
    related_hypothesis_ids: list[Identifier]
    related_evidence_gap_ids: list[Identifier]
    material_development_implications: list[NonEmptyText]
    knowledge_relationships: list[KnowledgeRelationship]
    targeted_research_queries: list[TargetedResearchQuery]
    qualification_disclaimer: NonEmptyText


class PublicMolecularAtlas(SignalModel):
    title: NonEmptyText
    subtitle: NonEmptyText
    disclaimer: NonEmptyText
    layers: list[AtlasCoverageItem]
    current_questions: list[NonEmptyText]
    discovery_counts: dict[str, int]
    source_status: NonEmptyText
    processing_status: NonEmptyText
    recent_discoveries: list[PublicAtlasDiscovery]
    candidate_records: list[PublicAtlasCandidateRecord]
    contribution_headline: NonEmptyText
    contribution_description: NonEmptyText
    contribution_fields: list[AtlasContributionField]
    contribution_steps: list[NonEmptyText]
    accepted_data_types: list[NonEmptyText]
    prohibited_submission: NonEmptyText
    cta_primary: NonEmptyText
    cta_secondary: NonEmptyText
    last_discovery_at: datetime | None = None
    last_processing_at: datetime | None = None
    scientific_intelligence: PublicScientificIntelligence | None = Field(
        default=None, alias="scientificIntelligence"
    )
