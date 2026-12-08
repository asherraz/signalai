import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from signalai.molecular_atlas import export_molecular_atlas, initial_molecular_atlas, run_discovery
from signalai.scientific_intelligence import (
    export_scientific_intelligence, public_discovery, run_scientific_synthesis,
)
from signalai.schemas.development_ops import DevelopmentOperationsState
from signalai.schemas.molecular_atlas import (
    AtlasAccessLevel, AtlasLayer, AtlasReviewPackage, AtlasReviewStatus,
    AtlasSourceKind, EvidenceQualificationStatus, MolecularAtlasSource,
)
from signalai.storage import publish_json


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def _source(source_id: str, *, layer=AtlasLayer.FUNCTIONAL_POTENCY, passage=None):
    excerpt = passage or (
        "The study reports that a defined extracellular-vesicle assay response varied with "
        "the measured preparation attributes under the tested in-vitro conditions."
    )
    return MolecularAtlasSource(
        source_id=source_id, source_name="Europe PMC", source_kind=AtlasSourceKind.PAPER,
        record_id=source_id.removeprefix("atlas-source-"),
        title="A source-grounded MSC-derived extracellular-vesicle potency study",
        source_url=f"https://europepmc.org/article/MED/{source_id.removeprefix('atlas-source-')}",
        publication_date="2026-11-01", authors=["Example A."], layers=[layer],
        search_query="extracellular vesicle potency", discovered_at=NOW,
        review_status=AtlasReviewStatus.ELIGIBLE_FOR_REVIEW,
        provenance_note="Test fixture from public metadata.",
        data_use_note="Test fixture; no raw files.",
        review_package=AtlasReviewPackage(
            package_id=f"review-{source_id}", source_id=source_id,
            relevance_summary="Potentially relevant to functional potency; requires human review.",
            access_level=AtlasAccessLevel.ABSTRACT, source_locator="Europe PMC abstract",
            source_excerpt=excerpt, extracted_layers=[layer],
            limitations=["Only the abstract was available."], ready_for_human_review=True,
            processed_at=NOW,
        ),
    )


def _root(tmp_path: Path, sources):
    (tmp_path / "state").mkdir()
    for name in ("development-docket.json", "development-operations.json", "signal-state.json"):
        shutil.copy2(ROOT / "state" / name, tmp_path / "state" / name)
    workspace = initial_molecular_atlas(now=NOW).model_copy(update={"sources": sources})
    publish_json(tmp_path / "state/molecular-atlas.json", workspace)
    return tmp_path


def test_source_grounded_insight_and_abstract_limitation(tmp_path):
    root = _root(tmp_path, [_source("atlas-source-100001")])
    scientific_before = (root / "state/signal-state.json").read_bytes()
    workspace = run_scientific_synthesis(root, now=NOW)
    assert len(workspace.scientific_insights) == 1
    insight = workspace.scientific_insights[0]
    assert insight.source_ids == ["atlas-source-100001"]
    assert insight.supporting_observations[0].source_passage.startswith("The study reports")
    assert any("abstract-only" in item for item in insight.limitations)
    assert insight.related_gap_ids == ["gap-potency-identity-characterization"]
    assert (root / "state/signal-state.json").read_bytes() == scientific_before


def test_insight_deduplication_and_material_revision(tmp_path):
    passage = "The abstract reports a reproducible assay association under the tested conditions."
    root = _root(tmp_path, [_source("atlas-source-100001", passage=passage)])
    first = run_scientific_synthesis(root, now=NOW)
    second = run_scientific_synthesis(root, now=NOW)
    assert len(second.scientific_insights) == 1
    assert len(second.insight_revisions) == len(first.insight_revisions)

    updated = second.model_copy(update={
        "sources": [*second.sources, _source("atlas-source-100002", passage=passage)]
    })
    publish_json(root / "state/molecular-atlas.json", updated)
    revised = run_scientific_synthesis(root, now=NOW)
    assert len(revised.scientific_insights) == 1
    assert revised.scientific_insights[0].source_ids == ["atlas-source-100001", "atlas-source-100002"]
    assert revised.insight_revisions[-1].revision_type.value == "strengthened_insight"


def test_relevant_source_becomes_candidate_dependency_without_reopening_gap(tmp_path):
    root = _root(tmp_path, [_source("atlas-source-100001")])
    before = DevelopmentOperationsState.model_validate_json(
        (root / "state/development-operations.json").read_text()
    )
    run_scientific_synthesis(root, now=NOW)
    after = DevelopmentOperationsState.model_validate_json(
        (root / "state/development-operations.json").read_text()
    )
    before_gap = before.evidence_gaps[0]
    after_gap = after.evidence_gaps[0]
    assert after_gap.status == before_gap.status
    assert "ev-atlas-100001" in after_gap.candidate_evidence_ids
    assert after_gap.dependency_fingerprint == before_gap.dependency_fingerprint


def test_unrelated_source_has_no_gap_link(tmp_path):
    source = _source("atlas-source-100003", layer=AtlasLayer.CELL_SOURCE)
    root = _root(tmp_path, [source])
    workspace = run_scientific_synthesis(root, now=NOW)
    assert workspace.scientific_insights[0].related_gap_ids == []
    operations = DevelopmentOperationsState.model_validate_json(
        (root / "state/development-operations.json").read_text()
    )
    assert "ev-atlas-100003" not in operations.evidence_gaps[0].candidate_evidence_ids


def test_keyword_matched_but_program_unrelated_abstract_is_not_synthesized(tmp_path):
    source = _source(
        "atlas-source-100005",
        layer=AtlasLayer.SURFACE_CHEMISTRY,
        passage=(
            "This oncology study reports a surface chemistry measurement in solid tumors. "
            "The assay distinguished treatment-associated tumor cell states."
        ),
    ).model_copy(update={
        "title": "Surface chemistry measurement in solid tumors",
    })
    root = _root(tmp_path, [source])
    workspace = run_scientific_synthesis(root, now=NOW)
    assert workspace.scientific_insights == []


def test_metadata_only_record_cannot_publish_finding():
    source = _source("atlas-source-100004")
    source = source.model_copy(update={
        "review_package": source.review_package.model_copy(update={"access_level": AtlasAccessLevel.METADATA_ONLY})
    })
    public = public_discovery(source)
    assert public.concise_source_grounded_finding is None
    assert public.evidence_qualification_status is EvidenceQualificationStatus.SCREENED_RESEARCH_CANDIDATE


def test_public_intelligence_is_valid_sanitized_and_counted(tmp_path):
    root = _root(tmp_path, [_source("atlas-source-100001")])
    workspace = run_scientific_synthesis(root, now=NOW)
    public = export_scientific_intelligence(workspace)
    assert public.total_discovered_sources == 1
    assert len(public.discovery_records) == public.total_discovered_sources
    assert public.screening_status_counts == {"eligible_for_review": 1}
    assert public.scientific_insights[0].source_ids == ["atlas-source-100001"]
    serialized = json.dumps(public.model_dump(mode="json"))
    assert "source_passage" not in serialized
    assert "prompt" not in serialized.lower()
    assert "model_response" not in serialized.lower()
    atlas = export_molecular_atlas(workspace)
    assert atlas.scientific_intelligence == public


def test_targeted_queries_and_knowledge_chain_are_stable(tmp_path):
    root = _root(tmp_path, [_source("atlas-source-100001")])
    first = run_scientific_synthesis(root, now=NOW)
    second = run_scientific_synthesis(root, now=NOW)
    assert len(first.targeted_queries) == len(second.targeted_queries) == 1
    assert first.targeted_queries[0].gap_id == "gap-potency-identity-characterization"
    pairs = {(item.source_type.value, item.target_type.value) for item in second.knowledge_relationships}
    assert ("literature", "scientific_insight") in pairs
    assert ("scientific_insight", "hypothesis") in pairs
    assert ("hypothesis", "evidence_gap") in pairs
    assert ("evidence_gap", "development_action") in pairs


def test_targeted_gap_query_participates_in_discovery_with_provenance(tmp_path):
    root = _root(tmp_path, [])
    workspace = run_scientific_synthesis(root, now=NOW)
    targeted = workspace.targeted_queries[0].query
    seen = []

    def discoverer(query, *, limit, now):
        seen.append(query)
        return []

    run_discovery(
        root, now=NOW, limit_per_query=1,
        paper_discoverer=discoverer, omics_discoverer=discoverer,
    )
    assert targeted in seen
    assert len(seen) == 2 * (len(workspace.search_queries) + 1)
