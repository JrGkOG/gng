import json

from experiments.compare_protocol import frozen_profile, plan_runs
from experiments.compare_report import build_comparison, write_comparison
from experiments.compare_store import Campaign, append_result, ledger_path, open_campaign, outbox_path
from flagsmith_integration.conversion_outbox import Outbox
from runner.ledger import EvidenceLedger
from runner.profiles import TrafficProfile
from runner.rollout import RolloutTiming

CAMPAIGN = Campaign("c06-v1-fallback", "lab-short", "short_api", "dr-doom-sample:local", "sha256:abc")
SHORT = frozen_profile("c06-v1", TrafficProfile.SHORT_API)


def completed(run_id, mode, *, eligible=True, converted=True, reason="all_requests_completed"):
    return {"run_id": run_id, "identity": f"sim-short_api-{run_id}", "seed": 1001, "status": "completed",
            "assigned_mode": mode, "eligible": eligible, "converted": converted, "reason": reason, "error": None}


def campaign(tmp_path, rows, timings=None, *, receipt_statuses=None):
    open_campaign(tmp_path, CAMPAIGN)
    ledger = EvidenceLedger(ledger_path(tmp_path))
    plan, client = plan_runs(SHORT, (1001,))[0]
    outbox = Outbox(outbox_path(tmp_path))
    for row in rows:
        append_result(tmp_path, row)
        if row["eligible"] and row["converted"]:
            status = (receipt_statuses or {}).get(row["run_id"], "delivered")
            if status is not None:
                entry = outbox.append_queued(row["identity"], "zero_dropped_requests", {}, 0)
                if status != "pending":
                    outbox.append_final(entry.event_id, status, None)
        if row["status"] == "completed":
            ledger.start_run(row["run_id"], plan, client)
            timing = (timings or {}).get(row["run_id"], RolloutTiming(100, 200, 5_100))
            ledger.finish_run(row["run_id"], (), timing=timing)
    return tmp_path


def floor_rows(mode, count, prefix):
    return [completed(f"{prefix}-{i}", mode) for i in range(count)]


def test_counts_per_arm_and_exclusions(tmp_path):
    root = campaign(tmp_path, [
        completed("run-a", "sleep_then_drain"),
        completed("run-b", "prestop_sleep", converted=False, reason="request_failed"),
        completed("run-c", "drain_then_exit", eligible=False, converted=False, reason="mode_mismatch"),
    ])

    report = build_comparison(root)

    assert report["arms"]["sleep_then_drain"]["assigned"] == 1
    assert report["arms"]["sleep_then_drain"]["valid"] == 1
    assert report["arms"]["sleep_then_drain"]["conversions"] == 1
    assert report["arms"]["prestop_sleep"]["valid"] == 1
    assert report["arms"]["prestop_sleep"]["conversions"] == 0
    assert report["arms"]["drain_then_exit"]["assigned"] == 1
    assert report["arms"]["drain_then_exit"]["valid"] == 0
    assert report["exclusions"] == {"mode_mismatch": 1}
    assert (report["protocol"], report["environment"]) == ("c06-v1-fallback", "lab-short")


def test_under_floor_is_inconclusive(tmp_path):
    report = build_comparison(campaign(tmp_path, [completed("run-a", "sleep_then_drain")]))

    assert report["verdict"] == "inconclusive"
    assert "prestop_sleep has 0 valid runs, below the floor of 50" in report["reasons"]


def test_all_arms_at_floor_is_ready(tmp_path):
    rows = floor_rows("prestop_sleep", 50, "c") + floor_rows("sleep_then_drain", 50, "s") + \
        floor_rows("drain_then_exit", 50, "d")

    report = build_comparison(campaign(tmp_path, rows))

    assert report["verdict"] == "ready_for_analysis"
    assert report["reasons"] == []


def test_pending_receipt_is_inconclusive(tmp_path):
    rows = floor_rows("prestop_sleep", 50, "c") + floor_rows("sleep_then_drain", 50, "s") + \
        floor_rows("drain_then_exit", 50, "d")
    root = campaign(tmp_path, rows, receipt_statuses={"s-0": "pending"})

    report = build_comparison(root)

    assert report["receipts"]["pending"] == 1
    assert report["verdict"] == "inconclusive"
    assert "1 conversion receipt(s) pending; run retry, then report" in report["reasons"]


def test_errored_and_canceled_rows_without_ledger(tmp_path):
    root = campaign(tmp_path, [
        {"run_id": "run-x", "identity": None, "seed": 1001, "status": "errored", "assigned_mode": None,
         "eligible": False, "converted": False, "reason": None, "error": "ValueError"},
        {"run_id": "run-y", "identity": None, "seed": 1002, "status": "canceled", "assigned_mode": None,
         "eligible": False, "converted": False, "reason": None, "error": None},
    ])

    report = build_comparison(root)

    assert (report["errored"], report["canceled"]) == (1, 1)
    assert not any("errored" in reason for reason in report["reasons"])


def test_over_60s_from_ledger_timing(tmp_path):
    root = campaign(tmp_path, [completed("run-a", "prestop_sleep"), completed("run-b", "prestop_sleep")],
                    timings={"run-a": RolloutTiming(100, 200, 60_101), "run-b": RolloutTiming(100, 200, 60_100)})

    arm = build_comparison(root)["arms"]["prestop_sleep"]

    assert arm["over_60s"] == 1
    assert arm["over_60s_rate"] == 0.5


def test_labels_and_never_a_winner(tmp_path):
    report = build_comparison(campaign(tmp_path, [completed("run-a", "prestop_sleep")]))

    assert report["labels"]["guardrail"] == "our own analysis (B ledger)"
    assert report["native"]["status"] == "unverified"
    assert "winner" not in json.dumps(report)
    assert "selected_mode" not in report


def test_write_comparison_creates_json(tmp_path):
    path = write_comparison(campaign(tmp_path, [completed("run-a", "prestop_sleep")]))

    assert path.name == "comparison.json"
    assert json.loads(path.read_text())["arms"]["prestop_sleep"]["assigned"] == 1


def three_full_arms():
    return floor_rows("prestop_sleep", 50, "c") + floor_rows("sleep_then_drain", 51, "s") + \
        floor_rows("drain_then_exit", 50, "d")


def test_rejected_receipt_excludes_only_that_run(tmp_path):
    root = campaign(tmp_path, three_full_arms(), receipt_statuses={"s-0": "rejected"})

    report = build_comparison(root)

    assert report["arms"]["sleep_then_drain"]["valid"] == 50
    assert report["arms"]["sleep_then_drain"]["conversions"] == 50
    assert report["exclusions"] == {"delivery_rejected": 1}
    assert report["verdict"] == "ready_for_analysis"


def test_pending_receipt_excludes_run_and_blocks_until_retried(tmp_path):
    root = campaign(tmp_path, three_full_arms(), receipt_statuses={"s-0": "pending"})

    report = build_comparison(root)

    assert report["arms"]["sleep_then_drain"]["valid"] == 50
    assert report["exclusions"] == {"delivery_pending": 1}
    assert report["verdict"] == "inconclusive"


def test_missing_conversion_receipts_are_excluded(tmp_path):
    cases = [
        completed("missing", "prestop_sleep"),
        completed("delivered", "prestop_sleep"),
    ]
    root = campaign(tmp_path, cases, receipt_statuses={"missing": None})
    report = build_comparison(root)
    assert report["exclusions"] == {"delivery_missing": 1}
    assert report["arms"]["prestop_sleep"]["conversions"] == 1

    outbox_path(root).unlink()
    report = build_comparison(root)
    assert report["exclusions"] == {"delivery_missing": 2}
    assert report["arms"]["prestop_sleep"]["valid"] == 0


def test_assignment_counts_include_noncompleted_assigned_runs(tmp_path):
    errored = completed("error", "prestop_sleep") | {"status": "errored", "eligible": False, "converted": False}
    canceled = completed("cancel", "prestop_sleep") | {"status": "canceled", "eligible": False, "converted": False}
    unassigned = canceled | {"run_id": "not-assigned", "assigned_mode": None}
    report = build_comparison(campaign(tmp_path, [errored, canceled, unassigned]))

    assert report["arms"]["prestop_sleep"]["assigned"] == 2
    assert report["arms"]["prestop_sleep"]["valid"] == 0
    assert report["unassigned"] == 1


def test_errored_runs_are_counted_but_do_not_block(tmp_path):
    rows = three_full_arms() + [
        {"run_id": "run-x", "identity": None, "seed": 1300, "status": "errored", "assigned_mode": None,
         "eligible": False, "converted": False, "reason": None, "error": "TimeoutError"},
    ]

    report = build_comparison(campaign(tmp_path, rows))

    assert report["errored"] == 1
    assert report["verdict"] == "ready_for_analysis"
