"""Summarise a `doom compare` campaign for C07-C09. It never picks a winner (that is C08)."""

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from experiments.compare_protocol import ARMS, FLOOR
from experiments.compare_store import ledger_path, outbox_path, read_campaign, read_results
from flagsmith_integration.conversions import _reconcile_outbox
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
    valid = [row for row in rows if row["eligible"]]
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


def _reasons(arms: dict, receipts: dict, errored: int) -> list[str]:
    reasons = [
        f"{mode} has {arm['valid']} valid runs, below the floor of {FLOOR}"
        for mode, arm in arms.items() if arm["valid"] < FLOOR
    ]
    if receipts["pending"]:
        reasons.append(f"{receipts['pending']} conversion receipt(s) pending")
    if receipts["rejected"]:
        reasons.append(f"{receipts['rejected']} conversion receipt(s) rejected")
    if errored:
        reasons.append(f"{errored} run(s) errored")
    return reasons


def build_comparison(root: Path) -> dict:
    root = Path(root)
    campaign = read_campaign(root)
    rows = read_results(root)
    ledger = EvidenceLedger(ledger_path(root)) if ledger_path(root).exists() else None
    completed = [row for row in rows if row["status"] == "completed"]
    arms = {mode: _arm_summary([r for r in completed if r["assigned_mode"] == mode], ledger) for mode in ARMS}
    exclusions = Counter(row["reason"] for row in completed if not row["eligible"])
    errored = sum(1 for row in rows if row["status"] == "errored")
    receipts = _receipts(root)
    reasons = _reasons(arms, receipts, errored)
    return {
        "protocol": campaign.protocol,
        "environment": campaign.environment,
        "profile": campaign.profile,
        "image_digest": campaign.image_digest,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "arms": arms,
        "exclusions": dict(sorted(exclusions.items())),
        "errored": errored,
        "canceled": sum(1 for row in rows if row["status"] == "canceled"),
        "receipts": receipts,
        "native": {"status": "checked manually in the Flagsmith dashboard"},
        "labels": {"guardrail": "our own analysis (B ledger)", "results": "exploratory"},
        "verdict": "inconclusive" if reasons else "ready_for_analysis",
        "reasons": reasons,
    }


def write_comparison(root: Path) -> Path:
    path = Path(root) / REPORT_FILE
    path.write_text(json.dumps(build_comparison(root), indent=2) + "\n", encoding="utf-8")
    return path
