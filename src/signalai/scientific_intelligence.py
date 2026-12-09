"""Source-grounded Molecular Atlas synthesis and sanitized public projection."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from signalai.schemas.development_ops import DevelopmentOperationsState, EvidenceGapStatus
from signalai.schemas.live import DevelopmentDocket
from signalai.schemas.molecular_atlas import (
    AtlasAccessLevel, AtlasLayer, AtlasReviewStatus, EvidenceQualificationStatus,
    InsightConfidence, InsightReviewStatus, InsightRevision, InsightRevisionType,
    KnowledgeNodeType, KnowledgeRelationship, MolecularAtlasSource,
    MolecularAtlasWorkspace, PublicScientificDiscovery, PublicScientificInsight,
    PublicScientificIntelligence, ScientificDomain, ScientificInsight,
    SupportingObservation, TargetedResearchQuery,
)
from signalai.storage import publish_json


_LAYER_DOMAINS = {
    AtlasLayer.CELL_SOURCE: ScientificDomain.SOURCE_CELL_BIOLOGY,
    AtlasLayer.MANUFACTURING_PROCESS: ScientificDomain.MANUFACTURING,
    AtlasLayer.SURFACE_CHEMISTRY: ScientificDomain.PRODUCT_IDENTITY,
    AtlasLayer.RNA_CARGO: ScientificDomain.EXTRACELLULAR_VESICLE_CARGO,
    AtlasLayer.PROTEIN_CARGO: ScientificDomain.EXTRACELLULAR_VESICLE_CARGO,
    AtlasLayer.LIPID_AND_METABOLITE_CARGO: ScientificDomain.EXTRACELLULAR_VESICLE_CARGO,
    AtlasLayer.SOLUBLE_SECRETOME: ScientificDomain.SECRETOME_BIOLOGY,
    AtlasLayer.FUNCTIONAL_POTENCY: ScientificDomain.POTENCY,
    AtlasLayer.PRODUCT_SIGNATURE: ScientificDomain.PRODUCT_IDENTITY,
}


def infer_scientific_domains(source: MolecularAtlasSource) -> list[ScientificDomain]:
    """Classify domains from stored record content without creating a finding."""

    domains = [_LAYER_DOMAINS[layer] for layer in source.layers if layer in _LAYER_DOMAINS]
    text = f"{source.title} {source.review_package.source_excerpt if source.review_package else ''}".casefold()
    keyword_domains = {
        ScientificDomain.CELL_STATE_OPTIMIZATION: ("priming", "precondition", "physioxia", "hypoxia", "3d culture", "expansion medium"),
        ScientificDomain.MECHANISM_OF_ACTION: ("mechanism", "autophagy", "pathway", "target repression"),
        ScientificDomain.FORMULATION_DELIVERY: ("intranasal", "delivery", "formulation", "biodistribution"),
        ScientificDomain.NEUROREGENERATION: ("neural", "brain", "spinal cord", "neuroregener"),
        ScientificDomain.BRAIN_AGING: ("brain aging", "cognitive aging", "senescence"),
        ScientificDomain.TRANSLATIONAL_EVIDENCE: ("translational", "clinical translation", "clinical application"),
        ScientificDomain.CLINICAL_MEASUREMENT: ("clinical measurement", "biomarker", "outcome measure"),
    }
    for domain, terms in keyword_domains.items():
        if any(term in text for term in terms):
            domains.append(domain)
    return list(dict.fromkeys(domains))


def qualification_status(source: MolecularAtlasSource) -> EvidenceQualificationStatus:
    if source.review_status is AtlasReviewStatus.REVIEWED:
        return EvidenceQualificationStatus.HUMAN_APPROVED_CANONICAL_EVIDENCE
    if source.review_status is AtlasReviewStatus.REJECTED:
        return EvidenceQualificationStatus.REJECTED
    if (
        source.review_status is AtlasReviewStatus.ELIGIBLE_FOR_REVIEW
        and source.review_package
        and source.review_package.access_level in {
            AtlasAccessLevel.ABSTRACT,
            AtlasAccessLevel.FULL_TEXT,
            AtlasAccessLevel.DATASET_DESCRIPTION,
        }
    ):
        return EvidenceQualificationStatus.RESEARCH_QUALIFIED
    if source.review_status in {AtlasReviewStatus.ELIGIBLE_FOR_REVIEW, AtlasReviewStatus.TRIAGE_REQUIRED}:
        return EvidenceQualificationStatus.SCREENED_RESEARCH_CANDIDATE
    return EvidenceQualificationStatus.DISCOVERED_LITERATURE


def _finding(source: MolecularAtlasSource) -> str | None:
    package = source.review_package
    if not package or package.access_level is AtlasAccessLevel.METADATA_ONLY:
        return None
    passage = re.sub(r"\s+", " ", package.source_excerpt).strip()
    if not passage or passage.casefold().rstrip(".") == source.title.casefold().rstrip("."):
        return None
    conclusion = re.search(r"(?:conclusions?|interpretation)\s*[:.-]\s*(.+)$", passage, re.IGNORECASE)
    if conclusion:
        sentence = re.split(r"(?<=[.!?])\s+", conclusion.group(1), maxsplit=1)[0]
    else:
        sentences = [item.strip() for item in re.split(r"(?<=[.!?])\s+", passage) if item.strip()]
        sentence = sentences[-1] if sentences else passage
    return sentence[:400].strip() or None


def _program_relevant_for_synthesis(source: MolecularAtlasSource) -> bool:
    """Require an explicit SGL-001 biology or delivery anchor for synthesis.

    Atlas layer classification is deliberately broad for discovery. A generic
    mention of surface chemistry, RNA, or potency is not enough to connect an
    oncology or measurement paper to the therapeutic program.
    """

    package = source.review_package
    if package is None:
        return False
    text = f"{source.title} {package.source_excerpt}".casefold()
    regenerative_platform = any(term in text for term in (
        "mesenchymal stem", "mesenchymal stromal", "msc-derived",
        "msc ev", "msc-ev", "secretome", "cell-free therapeutic",
    ))
    program_delivery_or_tissue = any(term in text for term in (
        "intranasal", "brain", "neural", "microglia", "spinal cord",
        "neuroinflamm", "neuroregener", "cognitive", "brain aging",
    ))
    therapeutic_system = any(term in text for term in (
        "extracellular vesicle", "exosome", "secretome", "cell-derived",
        "regenerative",
    ))
    return regenerative_platform or (program_delivery_or_tissue and therapeutic_system)


def _stored_journal(source: MolecularAtlasSource) -> str | None:
    if source.journal:
        return source.journal
    package = source.review_package
    if not package or not source.authors:
        return None
    passage = re.sub(r"\s+", " ", package.source_excerpt).strip()
    title = source.title.rstrip(".")
    author_text = source.authors[0].strip()
    if passage.casefold().startswith(title.casefold()) and passage.endswith(author_text):
        middle = passage[len(title): -len(author_text)].strip(" .")
        if middle and len(middle) <= 200:
            return middle
    return None


def public_discovery(source: MolecularAtlasSource) -> PublicScientificDiscovery:
    package = source.review_package
    numeric_pmid = source.pmid or (source.record_id if source.record_id.isdigit() else None)
    doi = source.doi or (source.record_id if source.record_id.startswith("10.") else None)
    return PublicScientificDiscovery(
        source_id=source.source_id,
        title=source.title,
        authors=source.authors,
        journal=_stored_journal(source),
        publication_date=source.publication_date,
        discovery_date=source.discovered_at,
        doi=doi,
        pmid=numeric_pmid,
        persistent_identifier=source.dataset_accession or source.record_id,
        source_url=source.source_url,
        scientific_domains=infer_scientific_domains(source),
        screening_status=source.review_status,
        concise_source_grounded_finding=_finding(source),
        program_relevance=package.relevance_summary if package else None,
        evidence_qualification_status=qualification_status(source),
        access_level=package.access_level if package else None,
    )


def _query_text(gap, matter) -> str:
    terms = [matter.title, gap.description, *gap.missing_information[:2]]
    text = " ".join(terms).casefold()
    words = re.findall(r"[a-z0-9-]+", text)
    stop = {"sgl-001", "needed", "before", "what", "the", "and", "for", "with", "into", "from", "lacks"}
    unique = [word for word in words if word not in stop]
    return " ".join(dict.fromkeys(unique))[:500]


def _relationship_id(*parts: str) -> str:
    return "knowledge-" + hashlib.sha256(":".join(parts).encode()).hexdigest()[:16]


def _insight_id(domain: ScientificDomain, finding: str) -> str:
    normalized = re.sub(r"\W+", " ", finding.casefold()).strip()
    return "insight-" + hashlib.sha256(f"{domain.value}:{normalized}".encode()).hexdigest()[:16]


def _matching_context(domain: ScientificDomain, docket: DevelopmentDocket, operations: DevelopmentOperationsState):
    preferred = {
        ScientificDomain.PRODUCT_IDENTITY: "matter-potency-identity-characterization",
        ScientificDomain.POTENCY: "matter-potency-identity-characterization",
        ScientificDomain.MANUFACTURING: "matter-potency-identity-characterization",
        ScientificDomain.NEUROREGENERATION: "matter-cognition-aging-model",
        ScientificDomain.BRAIN_AGING: "matter-cognition-aging-model",
        ScientificDomain.TRANSLATIONAL_EVIDENCE: "matter-cognition-aging-model",
    }.get(domain)
    matter = next((item for item in docket.matters if item.matter_id == preferred), None)
    gap = next((item for item in operations.evidence_gaps if item.matter_id == preferred and item.status is not EvidenceGapStatus.RESOLVED), None)
    return matter, gap


def run_scientific_synthesis(
    root: Path,
    *,
    now: datetime | None = None,
    max_new_insights: int = 8,
) -> MolecularAtlasWorkspace:
    """Synthesize only passage-grounded, research-qualified source material."""

    timestamp = now or datetime.now(timezone.utc)
    atlas_path = root / "state/molecular-atlas.json"
    operations_path = root / "state/development-operations.json"
    workspace = MolecularAtlasWorkspace.model_validate_json(atlas_path.read_text(encoding="utf-8"))
    docket = DevelopmentDocket.model_validate_json((root / "state/development-docket.json").read_text(encoding="utf-8"))
    operations = DevelopmentOperationsState.model_validate_json(operations_path.read_text(encoding="utf-8"))
    normalized_sources = [
        item.model_copy(update={
            "pmid": item.pmid or (item.record_id if item.record_id.isdigit() else None),
            "journal": _stored_journal(item),
        })
        for item in workspace.sources
    ]
    workspace = workspace.model_copy(update={"sources": normalized_sources})

    queries = {item.gap_id: item for item in workspace.targeted_queries if item.gap_id}
    direction_queries = [item for item in workspace.targeted_queries if not item.gap_id]
    for gap in operations.evidence_gaps:
        if gap.status is EvidenceGapStatus.RESOLVED:
            continue
        matter = next((item for item in docket.matters if item.matter_id == gap.matter_id), None)
        if matter is None:
            continue
        existing = queries.get(gap.gap_id)
        if existing is None:
            digest = hashlib.sha256(gap.gap_id.encode()).hexdigest()[:12]
            queries[gap.gap_id] = TargetedResearchQuery(
                query_id=f"atlas-query-{digest}", program_id=gap.program_id,
                matter_id=gap.matter_id, gap_id=gap.gap_id,
                direction_id="frontier-native-msc-secretome-ev",
                research_question=gap.description,
                query=_query_text(gap, matter),
                rationale="Targeted monitoring for the recorded evidence gap; retrieval does not resolve or reopen the matter by itself.",
                created_at=timestamp, updated_at=timestamp,
            )

    insights = {item.insight_id: item for item in workspace.scientific_insights}
    revisions = list(workspace.insight_revisions)
    qualified = [
        item for item in workspace.sources
        if qualification_status(item) in {
            EvidenceQualificationStatus.RESEARCH_QUALIFIED,
            EvidenceQualificationStatus.HUMAN_APPROVED_CANONICAL_EVIDENCE,
        }
        and _finding(item)
        and _program_relevant_for_synthesis(item)
    ]
    created = 0
    for source in sorted(qualified, key=lambda item: (item.discovered_at, item.source_id), reverse=True):
        if created >= max_new_insights:
            break
        finding = _finding(source)
        domains = infer_scientific_domains(source)
        if not finding or not domains:
            continue
        domain = domains[0]
        insight_id = _insight_id(domain, finding)
        observation = SupportingObservation(
            source_id=source.source_id,
            source_locator=source.review_package.source_locator,
            source_passage=source.review_package.source_excerpt[:1200],
            access_level=source.review_package.access_level,
        )
        matter, gap = _matching_context(domain, docket, operations)
        limitations = list(source.review_package.limitations)
        if source.review_package.access_level is AtlasAccessLevel.ABSTRACT:
            limitations.append("The finding is abstract-only; methods, context, and full results were not verified.")
        existing = insights.get(insight_id)
        if existing:
            if source.source_id in existing.source_ids:
                continue
            updated = existing.model_copy(update={
                "source_ids": [*existing.source_ids, source.source_id],
                "supporting_observations": [*existing.supporting_observations, observation],
                "limitations": list(dict.fromkeys([*existing.limitations, *limitations])),
                "updated_at": timestamp,
            })
            insights[insight_id] = updated
            revision_type = InsightRevisionType.STRENGTHENED
            summary = "A new research-qualified source added passage-grounded support; canonical evidence status is unchanged."
        else:
            implication = (
                f"May inform {matter.title}; human scientific review is required before any program-state change."
                if matter else
                "No current development-state implication is established; retain for research review."
            )
            insights[insight_id] = ScientificInsight(
                insight_id=insight_id,
                title=f"Research-qualified observation: {source.title[:140]}",
                scientific_domain=domain,
                concise_finding=finding,
                source_ids=[source.source_id], supporting_observations=[observation],
                limitations=limitations,
                confidence=(InsightConfidence.MODERATE if source.review_package.access_level is AtlasAccessLevel.FULL_TEXT else InsightConfidence.LOW),
                relevance_to_program=source.review_package.relevance_summary,
                related_matter_ids=[matter.matter_id] if matter else [],
                related_gap_ids=[gap.gap_id] if gap else [],
                related_hypothesis_ids=matter.linked_hypothesis_ids if matter else [],
                potential_development_implication=implication,
                review_status=InsightReviewStatus.RESEARCH_QUALIFIED,
                created_at=timestamp, updated_at=timestamp,
            )
            revision_type = InsightRevisionType.NEW_INSIGHT
            summary = "Created from a research-qualified source passage; not promoted to canonical Evidence."
            created += 1
        revision_id = f"revision-{insight_id.removeprefix('insight-')}-{len(revisions) + 1}"
        revisions.append(InsightRevision(
            revision_id=revision_id, insight_id=insight_id,
            revision_type=revision_type, summary=summary,
            source_ids=[source.source_id], created_at=timestamp,
        ))

    relationships: dict[str, KnowledgeRelationship] = {}
    for insight in insights.values():
        for source_id in insight.source_ids:
            rel = KnowledgeRelationship(
                relationship_id=_relationship_id(source_id, insight.insight_id, "supports"),
                source_type=KnowledgeNodeType.LITERATURE, source_id=source_id,
                target_type=KnowledgeNodeType.SCIENTIFIC_INSIGHT, target_id=insight.insight_id,
                relationship="supports", rationale="The insight records a bounded source passage from this research-qualified record.",
                source_ids=[source_id],
            )
            relationships[rel.relationship_id] = rel
        for hypothesis_id in insight.related_hypothesis_ids:
            rel = KnowledgeRelationship(
                relationship_id=_relationship_id(insight.insight_id, hypothesis_id, "informs"),
                source_type=KnowledgeNodeType.SCIENTIFIC_INSIGHT, source_id=insight.insight_id,
                target_type=KnowledgeNodeType.HYPOTHESIS, target_id=hypothesis_id,
                relationship="may_inform", rationale="Research-qualified insight is linked for investigation, not hypothesis validation.",
                source_ids=insight.source_ids,
            )
            relationships[rel.relationship_id] = rel
    for gap in operations.evidence_gaps:
        matter = next((item for item in docket.matters if item.matter_id == gap.matter_id), None)
        for hypothesis_id in matter.linked_hypothesis_ids if matter else []:
            rel = KnowledgeRelationship(
                relationship_id=_relationship_id(hypothesis_id, gap.gap_id, "constrained_by"),
                source_type=KnowledgeNodeType.HYPOTHESIS, source_id=hypothesis_id,
                target_type=KnowledgeNodeType.EVIDENCE_GAP, target_id=gap.gap_id,
                relationship="constrained_by", rationale="The canonical development matter links this hypothesis to the unresolved gap.",
            )
            relationships[rel.relationship_id] = rel
        for task in operations.work_items:
            if task.gap_id == gap.gap_id:
                rel = KnowledgeRelationship(
                    relationship_id=_relationship_id(gap.gap_id, task.task_id, "drives"),
                    source_type=KnowledgeNodeType.EVIDENCE_GAP, source_id=gap.gap_id,
                    target_type=KnowledgeNodeType.DEVELOPMENT_ACTION, target_id=task.task_id,
                    relationship="drives_action", rationale="The persisted work item was created to resolve this evidence gap.",
                )
                relationships[rel.relationship_id] = rel

    # Research-qualified sources become candidate dependencies only. The expected
    # canonical Evidence ID changes the dependency fingerprint only after human approval.
    gaps = []
    for gap in operations.evidence_gaps:
        source_ids = {
            source_id for insight in insights.values() if gap.gap_id in insight.related_gap_ids
            for source_id in insight.source_ids
        }
        expected = [f"ev-atlas-{source_id.removeprefix('atlas-source-')}" for source_id in sorted(source_ids)]
        gaps.append(gap.model_copy(update={
            "candidate_evidence_ids": list(dict.fromkeys([*gap.candidate_evidence_ids, *expected]))
        }))
    updated_operations = operations.model_copy(update={"evidence_gaps": gaps, "updated_at": timestamp})
    updated = workspace.model_copy(update={
        "schema_version": "2.0",
        "scientific_insights": list(insights.values()),
        "insight_revisions": revisions,
        "knowledge_relationships": list(relationships.values()),
        "targeted_queries": [*queries.values(), *direction_queries],
        "updated_at": timestamp,
    })
    publish_json(atlas_path, updated)
    publish_json(operations_path, updated_operations)
    return updated


def export_scientific_intelligence(workspace: MolecularAtlasWorkspace) -> PublicScientificIntelligence:
    discoveries = [public_discovery(item) for item in sorted(
        workspace.sources, key=lambda item: (item.discovered_at, item.source_id), reverse=True
    )]
    months = Counter(item.discovered_at.strftime("%Y-%m") for item in workspace.sources)
    statuses = Counter(item.review_status.value for item in workspace.sources)
    domains = Counter(domain.value for item in workspace.sources for domain in infer_scientific_domains(item))
    public_insights = [PublicScientificInsight(
        insight_id=item.insight_id, title=item.title, scientific_domain=item.scientific_domain,
        concise_finding=item.concise_finding, source_ids=item.source_ids,
        limitations=item.limitations, confidence=item.confidence,
        relevance_to_program=item.relevance_to_program,
        related_matter_ids=item.related_matter_ids, related_gap_ids=item.related_gap_ids,
        related_hypothesis_ids=item.related_hypothesis_ids,
        potential_development_implication=item.potential_development_implication,
        review_status=item.review_status, created_at=item.created_at, updated_at=item.updated_at,
    ) for item in workspace.scientific_insights]
    return PublicScientificIntelligence(
        total_discovered_sources=len(workspace.sources),
        new_discoveries_over_time=dict(sorted(months.items())),
        screening_status_counts=dict(sorted(statuses.items())),
        source_counts_by_scientific_domain=dict(sorted(domains.items())),
        discovery_records=discoveries,
        latest_discoveries=discoveries[:30],
        scientific_insights=public_insights,
        insight_revision_history=workspace.insight_revisions,
        related_hypothesis_ids=sorted({i for item in workspace.scientific_insights for i in item.related_hypothesis_ids}),
        related_evidence_gap_ids=sorted({i for item in workspace.scientific_insights for i in item.related_gap_ids}),
        material_development_implications=list(dict.fromkeys(
            item.potential_development_implication for item in workspace.scientific_insights
        )),
        knowledge_relationships=workspace.knowledge_relationships,
        targeted_research_queries=workspace.targeted_queries,
        qualification_disclaimer=(
            "Discovered and research-qualified literature is not canonical SGL-001 Evidence. "
            "Only explicit human approval may promote a source into canonical Evidence or authorize state mutation."
        ),
    )
