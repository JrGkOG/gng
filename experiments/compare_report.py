"""Summarise a `doom compare` campaign for C07-C09. It never picks a winner (that is C08)."""

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from experiments.compare_protocol import ARMS, FLOOR
from experiments.compare_store import ledger_path, outbox_path, read_campaign, read_results
from flagsmith_integration.conversion_outbox import PENDING, REJECTED, Outbox, event_id_for
from flagsmith_integration.conversions import _reconcile_outbox
from runner.scoring import CONVERSION
from runner.ledger import EvidenceLedger

GUARDRAIL_LIMIT_MS = 60_000
REPORT_FILE = "comparison.json"


def _guardrail_ms(ledger: EvidenceLedger | None, run_id: str) -> int | None:
    if ledger is None:
        return None
    try:
        timing = ledger.read_run(run_id)["rollout_timing"]
    except KeyError:
        return None
    if timing is None or timing["guardrail_complete_offset_ms"] is None:
        return None
    return timing["guardrail_complete_offset_ms"] - timing["patch_ack_offset_ms"]


def _arm_summary(rows: list[dict], ledger: EvidenceLedger | None) -> dict:
    valid = [row for row in rows if row["status"] == "completed" and row["eligible"]]
    over = sum(
        1 for row in valid
        if (duration := _guardrail_ms(ledger, row["run_id"])) is not None and duration > GUARDRAIL_LIMIT_MS
    )
    return {
        "assigned": len(rows),
        "valid": len(valid),
        "conversions": sum(1 for row in valid if row["converted"]),
        "over_60s": over,
        "over_60s_rate": over / len(valid) if valid else None,
    }


def _receipts(root: Path) -> dict:
    if not outbox_path(root).exists():
        return {"delivered": 0, "pending": 0, "rejected": 0}
    reconciled = _reconcile_outbox(outbox_path(root))
    return {key: reconciled[key] for key in ("delivered", "pending", "rejected")}


def _with_delivery(row: dict, outbox: Outbox | None) -> dict:
    """PROTOCOL section 4: a conversion that is rejected, or still pending, excludes its run."""
    if not (row["eligible"] and row["converted"]):
        return row
    entry = outbox.get(event_id_for(row["identity"], CONVERSION)) if outbox is not None else None
    if entry is None:
        return row | {"eligible": False, "reason": "delivery_missing"}
    status = entry.status
    if status in (PENDING, REJECTED):
        return row | {"eligible": False, "reason": f"delivery_{status}"}
    return row


def _reasons(arms: dict, exclusions: Counter) -> list[str]:
    """Errored runs and rejected deliveries are counted exclusions (section 4), not blockers."""
    reasons = [
        f"{mode} has {arm['valid']} valid runs, below the floor of {FLOOR}"
        for mode, arm in arms.items() if arm["valid"] < FLOOR
    ]
    if exclusions["delivery_pending"]:
        reasons.append(f"{exclusions['delivery_pending']} conversion receipt(s) pending; run retry, then report")
    return reasons


def build_comparison(root: Path) -> dict:
    root = Path(root)
    campaign = read_campaign(root)
    rows = read_results(root)
    ledger = EvidenceLedger(ledger_path(root)) if ledger_path(root).exists() else None
    outbox = Outbox(outbox_path(root)) if outbox_path(root).exists() else None
    outcomes = [_with_delivery(row, outbox) if row["status"] == "completed" else row for row in rows]
    arms = {mode: _arm_summary([r for r in outcomes if r["assigned_mode"] == mode], ledger) for mode in ARMS}
    exclusions = Counter(row["reason"] for row in outcomes if row["status"] == "completed" and not row["eligible"])
    errored = sum(1 for row in rows if row["status"] == "errored")
    receipts = _receipts(root)
    reasons = _reasons(arms, exclusions)
    return {
        "protocol": campaign.protocol,
        "environment": campaign.environment,
        "experiment_id": campaign.experiment_id,
        "profile": campaign.profile,
        "image_digest": campaign.image_digest,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "arms": arms,
        "exclusions": dict(sorted(exclusions.items())),
        "unassigned": sum(1 for row in outcomes if row["assigned_mode"] is None),
        "errored": errored,
        "canceled": sum(1 for row in rows if row["status"] == "canceled"),
        "receipts": receipts,
        "native": {"status": "unverified", "detail": "Verify native results in the Flagsmith dashboard."},
        "labels": {"guardrail": "our own analysis (B ledger)", "results": "exploratory (local evidence only)"},
        "verdict": "inconclusive" if reasons else "ready_for_analysis",
        "reasons": reasons,
    }


def write_comparison(root: Path) -> Path:
    path = Path(root) / REPORT_FILE
    path.write_text(json.dumps(build_comparison(root), indent=2) + "\n", encoding="utf-8")
    return path
