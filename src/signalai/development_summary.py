"""Weekly summary derived only from recorded development-operation events."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from signalai.schemas.development_ops import DevelopmentOperationsState, EvidenceGapStatus


def write_weekly_development_summary(root: Path, *, now: datetime | None = None) -> Path:
    timestamp = now or datetime.now(timezone.utc)
    operations = DevelopmentOperationsState.model_validate_json(
        (root / "state/development-operations.json").read_text(encoding="utf-8")
    )
    cutoff = timestamp - timedelta(days=7)
    checks = [item for item in operations.recent_checks if item.checked_at >= cutoff]
    unresolved = [item for item in operations.evidence_gaps if item.status is not EvidenceGapStatus.RESOLVED]
    payload = {
        "week_ending": timestamp.date().isoformat(),
        "program_id": operations.program_id,
        "checks": [item.model_dump(mode="json") for item in checks],
        "material_event_count": sum(item.material_change for item in checks),
        "unresolved_gap_ids": [item.gap_id for item in unresolved],
        "blocked_external_gap_ids": [
            item.gap_id for item in unresolved
            if item.status is EvidenceGapStatus.BLOCKED_ON_EXTERNAL_INPUT
        ],
    }
    destination = root / "reports" / f"development-summary-{timestamp:%Y-W%W}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return destination
