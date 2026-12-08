"""Sanitized public projection of development operations."""

from signalai.schemas.development_ops import (
    DevelopmentOperationsState, DevelopmentOwnerType, DevelopmentWorkStatus,
    EvidenceGapStatus, PublicDevelopmentAction, PublicDevelopmentOperations,
)
from signalai.schemas.live import DevelopmentDocket, MatterStatus


def export_development_operations(
    operations: DevelopmentOperationsState,
    docket: DevelopmentDocket,
) -> PublicDevelopmentOperations:
    actionable = {DevelopmentWorkStatus.OPEN, DevelopmentWorkStatus.READY, DevelopmentWorkStatus.IN_PROGRESS}
    unresolved = {status for status in EvidenceGapStatus if status is not EvidenceGapStatus.RESOLVED}
    latest = operations.recent_checks[-1] if operations.recent_checks else None
    material = next((item for item in reversed(operations.recent_checks) if item.material_change), None)
    focus = None
    if latest and latest.action.matter_id:
        focus = next((item.title for item in docket.matters if item.matter_id == latest.action.matter_id), None)
    if focus is None:
        ready = next(
            (item for item in operations.work_items if item.status in {DevelopmentWorkStatus.OPEN, DevelopmentWorkStatus.READY, DevelopmentWorkStatus.IN_PROGRESS}),
            None,
        )
        if ready and ready.matter_id:
            focus = next((item.title for item in docket.matters if item.matter_id == ready.matter_id), None)
    actions = [
        PublicDevelopmentAction(
            actionType=item.action_type,
            title=item.title,
            status=item.status.value,
            ownerType=item.owner_type,
        )
        for item in operations.work_items
        if item.status is not DevelopmentWorkStatus.COMPLETED
    ][-10:]
    return PublicDevelopmentOperations(
        currentDevelopmentFocus=focus,
        actionableWorkCount=(
            sum(item.status in actionable for item in operations.work_items)
            + sum(item.status is MatterStatus.OPEN for item in docket.matters)
        ),
        unresolvedEvidenceGapCount=sum(item.status in unresolved for item in operations.evidence_gaps),
        blockedMatterCount=sum(item.status is MatterStatus.BLOCKED for item in docket.matters),
        humanDecisionsAwaitingReview=sum(
            item.owner_type in {DevelopmentOwnerType.FOUNDER, DevelopmentOwnerType.HUMAN_SCIENTIFIC_REVIEW}
            and item.status is DevelopmentWorkStatus.AWAITING_HUMAN_REVIEW
            for item in operations.work_items
        ),
        latestMaterialDevelopmentEvent=material,
        latestAutonomousCheck=latest,
        recentMeaningfulActions=actions,
        simulationStatus=operations.policy.clinical_simulation,
        hypothesisGenerationStatus=operations.policy.hypothesis_generation,
    )
