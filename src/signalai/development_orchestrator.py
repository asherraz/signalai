"""Dependency-aware orchestration above the bounded SignalRB review cycle."""

from __future__ import annotations

import hashlib
import json
from os import environ
from datetime import datetime, timezone
from pathlib import Path

from signalai.client import ModelClient, OpenAIResponsesClient
from signalai.live import LiveRunOrchestrator
from signalai.live_selector import select_current_matter
from signalai.publisher import publish_current_public_state
from signalai.schemas import SignalState
from signalai.schemas.development_ops import (
    DevelopmentActionSelection, DevelopmentActionType, DevelopmentCheck,
    DevelopmentCheckOutcome, DevelopmentOperationsState, DevelopmentOwnerType,
    DevelopmentWorkItem, DevelopmentWorkStatus, EvidenceGap,
    EvidenceGapResolutionType, EvidenceGapStatus,
)
from signalai.schemas.live import DevelopmentDocket, LiveRun, LiveRunHistory, MatterStatus
from signalai.storage import RunStore, new_run_id, publish_json


POTENCY_MATTER_ID = "matter-potency-identity-characterization"
POTENCY_GAP_ID = "gap-potency-identity-characterization"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def dependency_fingerprint(gap: EvidenceGap, scientific: SignalState) -> str:
    """Hash only declared dependencies; unrelated evidence cannot reopen a gap."""

    canonical_ids = {item.evidence_id for item in scientific.evidence}
    # Atlas candidates are prospective dependencies only. They may affect the
    # fingerprint after human approval has created a canonical Evidence record.
    relevant = set(gap.dependency_ids) | (set(gap.candidate_evidence_ids) & canonical_ids)
    records = [
        item.model_dump(mode="json")
        for item in scientific.evidence
        if item.evidence_id in relevant
    ]
    payload = {"dependency_ids": sorted(relevant), "records": sorted(records, key=lambda x: x["evidence_id"])}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _history_review_ids(history: LiveRunHistory, matter_id: str) -> list[str]:
    return [f"signalrb-{run.run_id}" for run in history.runs if run.selected_matter.matter_id == matter_id]


def migrate_historical_operations(
    docket: DevelopmentDocket,
    history: LiveRunHistory,
    scientific: SignalState,
    *,
    now: datetime,
) -> tuple[DevelopmentOperationsState, DevelopmentDocket]:
    """Represent the repeated potency review as one unresolved operational gap."""

    reviews = _history_review_ids(history, POTENCY_MATTER_ID)
    if not reviews:
        return DevelopmentOperationsState(program_id=docket.program_id, updated_at=now), docket
    matter = next(item for item in docket.matters if item.matter_id == POTENCY_MATTER_ID)
    matching_runs = [run for run in history.runs if run.selected_matter.matter_id == POTENCY_MATTER_ID]
    seed = EvidenceGap(
        gap_id=POTENCY_GAP_ID,
        program_id=docket.program_id,
        matter_id=matter.matter_id,
        description="SGL-001 lacks product-specific evidence linking identity and potency measures to reproducible lot comparison.",
        missing_information=[
            "Program-specific orthogonal identity criteria for the intended SGL-001 product.",
            "A fit-for-purpose potency assay linked to defined product attributes.",
            "Product-specific lot and assay data sufficient for comparability assessment.",
        ],
        resolution_type=EvidenceGapResolutionType.LABORATORY_EXPERIMENT,
        priority=matter.priority,
        status=EvidenceGapStatus.ACTIONABLE,
        owner_type=DevelopmentOwnerType.LABORATORY,
        dependency_ids=matter.linked_evidence_ids,
        acceptance_criteria=[
            "Identity criteria and methods are documented for SGL-001.",
            "A potency method and prespecified interpretation criteria are documented.",
            "Evidence is reviewed before any scientific-state mutation.",
        ],
        created_at=matching_runs[0].completed_at,
        updated_at=now,
            last_reviewed_at=matching_runs[-1].completed_at,
        originating_review_id=reviews[0],
        related_review_ids=reviews,
        dependency_fingerprint="pending",
        last_reviewed_dependency_fingerprint="pending",
        selection_count=len(reviews),
    )
    fingerprint = dependency_fingerprint(seed, scientific)
    gap = seed.model_copy(update={
        "dependency_fingerprint": fingerprint,
        "last_reviewed_dependency_fingerprint": fingerprint,
    })
    task = DevelopmentWorkItem(
        task_id="task-potency-identity-evidence-requirements",
        program_id=docket.program_id,
        matter_id=matter.matter_id,
        gap_id=gap.gap_id,
        title="Define the evidence package required to resolve the potency and identity gap",
        action_type=DevelopmentActionType.IDENTIFY_EVIDENCE_REQUIREMENTS,
        owner_type=DevelopmentOwnerType.HUMAN_SCIENTIFIC_REVIEW,
        dependency_ids=matter.linked_evidence_ids,
        expected_deliverable="A reviewed identity/potency evidence requirement and external work package; no experiment is implied to have occurred.",
        acceptance_criteria=gap.acceptance_criteria,
        status=DevelopmentWorkStatus.READY,
        priority=matter.priority,
        human_approval_required=True,
        source_references=reviews,
        created_at=now,
        updated_at=now,
    )
    updated_docket = docket.model_copy(update={
        "updated_at": now,
        "matters": [
            item.model_copy(update={"status": MatterStatus.BLOCKED}) if item.matter_id == matter.matter_id else item
            for item in docket.matters
        ],
    })
    return DevelopmentOperationsState(
        program_id=docket.program_id,
        updated_at=now,
        evidence_gaps=[gap],
        work_items=[task],
    ), updated_docket


def load_or_migrate_operations(
    root: Path, *, now: datetime | None = None
) -> tuple[DevelopmentOperationsState, DevelopmentDocket, SignalState]:
    timestamp = now or _now()
    scientific = SignalState.model_validate_json((root / "state/signal-state.json").read_text())
    docket = DevelopmentDocket.model_validate_json((root / "state/development-docket.json").read_text())
    history = LiveRunHistory.model_validate_json((root / "state/live-runs.json").read_text())
    path = root / "state/development-operations.json"
    if path.exists():
        operations = DevelopmentOperationsState.model_validate_json(path.read_text())
    else:
        operations, docket = migrate_historical_operations(docket, history, scientific, now=timestamp)
    return operations, docket, scientific


def _reconcile_dependencies(
    operations: DevelopmentOperationsState,
    docket: DevelopmentDocket,
    scientific: SignalState,
    now: datetime,
) -> tuple[DevelopmentOperationsState, DevelopmentDocket]:
    reopened: set[str] = set()
    gaps = []
    for gap in operations.evidence_gaps:
        current = dependency_fingerprint(gap, scientific)
        update = {"dependency_fingerprint": current}
        if (
            gap.status in {EvidenceGapStatus.BLOCKED_ON_EXTERNAL_INPUT, EvidenceGapStatus.DEFERRED}
            and current != gap.last_reviewed_dependency_fingerprint
        ):
            update.update({"status": EvidenceGapStatus.ACTIONABLE, "updated_at": now})
            reopened.add(gap.matter_id)
        gaps.append(gap.model_copy(update=update))
    matters = [
        item.model_copy(update={"status": MatterStatus.OPEN})
        if item.matter_id in reopened and item.status is MatterStatus.BLOCKED else item
        for item in docket.matters
    ]
    return (
        operations.model_copy(update={"evidence_gaps": gaps, "updated_at": now}),
        docket.model_copy(update={"matters": matters, "updated_at": now}) if reopened else docket,
    )


def select_development_action(
    operations: DevelopmentOperationsState, docket: DevelopmentDocket
) -> DevelopmentActionSelection:
    ready = [item for item in operations.work_items if item.status is DevelopmentWorkStatus.READY]
    if ready:
        priority_order = {value: index for index, value in enumerate(type(ready[0].priority))}
        item = min(ready, key=lambda x: (priority_order[x.priority], x.created_at, x.task_id))
        return DevelopmentActionSelection(
            action_type=item.action_type,
            reason="A persistent evidence-gap work item is ready and can advance without repeating a full review panel.",
            matter_id=item.matter_id,
            gap_id=item.gap_id,
            task_id=item.task_id,
        )
    try:
        counts: dict[str, int] = {}
        last_selected: dict[str, datetime] = {}
        for check in operations.recent_checks:
            matter_id = check.action.matter_id
            if matter_id:
                counts[matter_id] = counts.get(matter_id, 0) + 1
                last_selected[matter_id] = check.checked_at
        for gap in operations.evidence_gaps:
            counts[gap.matter_id] = max(counts.get(gap.matter_id, 0), gap.selection_count)
            if gap.last_reviewed_at:
                last_selected[gap.matter_id] = max(
                    last_selected.get(gap.matter_id, gap.last_reviewed_at), gap.last_reviewed_at
                )
        matter, reason = select_current_matter(
            docket, selection_counts=counts, last_selected_at=last_selected
        )
    except Exception as exc:
        from signalai.live_selector import NoOpenMattersError
        if not isinstance(exc, NoOpenMattersError):
            raise
        return DevelopmentActionSelection(
            action_type=DevelopmentActionType.NO_ACTIONABLE_WORK,
            reason="No review-ready matter or ready development work item exists; dependencies are unchanged.",
        )
    return DevelopmentActionSelection(
        action_type=DevelopmentActionType.REVIEW_READY_MATTER,
        reason=reason,
        matter_id=matter.matter_id,
    )


class DevelopmentOrchestrator:
    def __init__(self, *, client: ModelClient | None = None, root: Path, now_factory=_now) -> None:
        self.client = client
        self.root = root
        self.now_factory = now_factory

    def run(self, *, run_id: str | None = None) -> DevelopmentCheck:
        active_id = run_id or new_run_id()
        now = self.now_factory()
        store = RunStore(self.root / "development-runs", active_id)
        operations, docket, scientific = load_or_migrate_operations(self.root, now=now)
        operations, docket = _reconcile_dependencies(operations, docket, scientific, now)
        action = select_development_action(operations, docket)
        store.write_json("00-development-input.json", {
            "program_id": scientific.program.program_id,
            "docket_version": docket.version,
            "dependency_fingerprints": {g.gap_id: g.dependency_fingerprint for g in operations.evidence_gaps},
        })
        store.write_json("01-selected-action.json", action)
        live_run: LiveRun | None = None
        if action.action_type is DevelopmentActionType.REVIEW_READY_MATTER:
            client = self.client or OpenAIResponsesClient.from_env()
            live_run = LiveRunOrchestrator(client=client, root=self.root, now_factory=self.now_factory).run(
                run_id=active_id, selected_matter_id=action.matter_id
            )
            docket = DevelopmentDocket.model_validate_json((self.root / "state/development-docket.json").read_text())
            if live_run.chair_determination == "evidence_gap":
                operations, docket = self._record_live_gap(operations, docket, live_run, now)
            outcome = (
                DevelopmentCheckOutcome.MATERIAL_SCIENTIFIC_DEVELOPMENT
                if live_run.scientific_state_changed else
                DevelopmentCheckOutcome.HUMAN_DECISION_REQUIRED
                if live_run.chair_determination == "human_decision_required" else
                DevelopmentCheckOutcome.EXTERNAL_DEPENDENCY
                if live_run.chair_determination == "evidence_gap" else
                DevelopmentCheckOutcome.OPERATIONAL_CHECK
            )
            summary = live_run.what_changed
        elif action.action_type is DevelopmentActionType.NO_ACTIONABLE_WORK:
            outcome = DevelopmentCheckOutcome.IDLE_AWAITING_INPUT
            summary = "Autonomous check completed successfully; no dependency changed and no actionable work was available."
        else:
            operations = self._prepare_work_item(operations, action, now)
            outcome = DevelopmentCheckOutcome.EXTERNAL_DEPENDENCY
            summary = "Prepared the bounded evidence requirement for human/external execution; no scientific state changed."
        check = DevelopmentCheck(
            check_id=active_id,
            program_id=scientific.program.program_id,
            checked_at=now,
            action=action,
            outcome=outcome,
            summary=summary,
            material_change=bool(live_run and live_run.scientific_state_changed),
            live_run_id=live_run.run_id if live_run else None,
        )
        operations = operations.model_copy(update={
            "updated_at": now,
            "recent_checks": [*operations.recent_checks[-89:], check],
        })
        store.write_json("02-development-check.json", check)
        store.write_json("03-updated-operations.json", operations)
        publish_json(self.root / "state/development-operations.json", operations)
        publish_json(self.root / "state/development-docket.json", docket)
        from signalai.therapeutic_frontiers import allocate_portfolio_research_if_due
        allocate_portfolio_research_if_due(
            self.root, now=now,
            flagship_allocation=float(environ.get("SIGNALAI_FLAGSHIP_RESEARCH_ALLOCATION", "0.7")),
        )
        publish_current_public_state(self.root, generated_at=now)
        store.write_json("99-development-complete.json", {"check_id": active_id, "status": "succeeded"})
        return check

    def _prepare_work_item(self, operations, action, now):
        items = []
        for item in operations.work_items:
            if item.task_id == action.task_id:
                item = item.model_copy(update={
                    "status": DevelopmentWorkStatus.AWAITING_HUMAN_REVIEW
                    if item.human_approval_required else DevelopmentWorkStatus.AWAITING_EXTERNAL_INPUT,
                    "updated_at": now,
                })
            items.append(item)
        gaps = [
            gap.model_copy(update={"status": EvidenceGapStatus.BLOCKED_ON_EXTERNAL_INPUT, "updated_at": now})
            if gap.gap_id == action.gap_id else gap for gap in operations.evidence_gaps
        ]
        return operations.model_copy(update={"work_items": items, "evidence_gaps": gaps})

    def _record_live_gap(self, operations, docket, run, now):
        matter = next(item for item in docket.matters if item.matter_id == run.selected_matter.matter_id)
        existing = next((g for g in operations.evidence_gaps if g.matter_id == matter.matter_id and g.status is not EvidenceGapStatus.RESOLVED), None)
        gap_id = existing.gap_id if existing else f"gap-{matter.matter_id.removeprefix('matter-')}"
        missing = [item.evidence_gap for item in run.reviewer_conclusions if item.evidence_gap]
        missing.extend(req for item in run.reviewer_conclusions for req in item.requested_evidence)
        missing = list(dict.fromkeys(missing)) or [run.next_action]
        review_id = f"signalrb-{run.run_id}"
        base = EvidenceGap(
            gap_id=gap_id, program_id=run.program_id, matter_id=matter.matter_id,
            description=f"Evidence remains insufficient to resolve: {matter.question}",
            missing_information=missing,
            resolution_type=existing.resolution_type if existing else EvidenceGapResolutionType.LABORATORY_EXPERIMENT,
            priority=matter.priority, status=EvidenceGapStatus.ACTIONABLE,
            owner_type=existing.owner_type if existing else DevelopmentOwnerType.HUMAN_SCIENTIFIC_REVIEW,
            dependency_ids=list(dict.fromkeys([*matter.linked_evidence_ids, *(existing.dependency_ids if existing else [])])),
            candidate_evidence_ids=existing.candidate_evidence_ids if existing else [],
            acceptance_criteria=existing.acceptance_criteria if existing else [run.next_action],
            created_at=existing.created_at if existing else now, updated_at=now,
            last_reviewed_at=now, originating_review_id=existing.originating_review_id if existing else review_id,
            related_review_ids=list(dict.fromkeys([*(existing.related_review_ids if existing else []), review_id])),
            dependency_fingerprint="pending", last_reviewed_dependency_fingerprint="pending",
            selection_count=(existing.selection_count if existing else 0) + 1,
        )
        fingerprint = dependency_fingerprint(base, SignalState.model_validate_json((self.root / "state/signal-state.json").read_text()))
        gap = base.model_copy(update={"dependency_fingerprint": fingerprint, "last_reviewed_dependency_fingerprint": fingerprint})
        gaps = [g for g in operations.evidence_gaps if g.gap_id != gap.gap_id] + [gap]
        task_id = f"task-{gap.gap_id.removeprefix('gap-')}-requirements"
        tasks = [item for item in operations.work_items if item.task_id != task_id]
        tasks.append(DevelopmentWorkItem(
            task_id=task_id, program_id=run.program_id, matter_id=matter.matter_id, gap_id=gap.gap_id,
            title=f"Define evidence requirements for {matter.title}",
            action_type=DevelopmentActionType.IDENTIFY_EVIDENCE_REQUIREMENTS,
            owner_type=DevelopmentOwnerType.HUMAN_SCIENTIFIC_REVIEW,
            dependency_ids=matter.linked_evidence_ids, expected_deliverable=run.next_action,
            acceptance_criteria=[run.next_action], status=DevelopmentWorkStatus.READY,
            priority=matter.priority, human_approval_required=True, source_references=[review_id],
            created_at=now, updated_at=now,
        ))
        docket = docket.model_copy(update={
            "updated_at": now,
            "matters": [item.model_copy(update={"status": MatterStatus.BLOCKED}) if item.matter_id == matter.matter_id else item for item in docket.matters],
        })
        return operations.model_copy(update={"evidence_gaps": gaps, "work_items": tasks}), docket
