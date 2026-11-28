"""Offline unit tests for Gate 1b keep-alive comparison logic in rehearse_kind.py (A06)."""

from __future__ import annotations

from tests.service.rehearse_kind import (
    CLIENT,
    build_keepalive_comparison,
    build_live_flip_report,
    reconcile_rehearsal_result,
)


def _sample_evidence(mode: str, *, idle_closed: int, conn_close_sent: bool) -> list[dict]:
    return [
        {"event": "service_started"},
        {"event": "prestop_received"},
        {
            "event": "shutdown_mode_applied",
            "applied_mode": mode,
            "variant": mode,
            "evaluation_source": "forced_replay",
            "exposure_status": "forced_no_exposure",
            "fallback_reason": None,
        },
        {"event": "sigterm_received"},
        {"event": "stop_accepting_started", "idle_connections_closed": idle_closed},
        {
            "event": "request_completed",
            "request_id": "long-18s",
            "http_status": 200,
            "aborted": False,
            "connection_close_sent": conn_close_sent,
        },
        {"event": "drain_completed", "actual_drain_ms": 8200.0, "timed_out": False},
        {"event": "process_exiting"},
    ]


def test_reconcile_separates_warmup_and_counts_connection_close_a06() -> None:
    rows = [
        {"id": "warmup-00", "status": 200, "pod": "old-uid", "conn_hdr": None, "warmup": True},
        {"id": "warmup-01", "status": 200, "pod": "old-uid", "conn_hdr": None, "warmup": True},
        {"id": "short-000", "status": 200, "pod": "new-uid", "conn_hdr": None, "warmup": False},
        {"id": "long-18s", "status": 200, "pod": "old-uid", "conn_hdr": "close", "warmup": False},
    ]
    res = reconcile_rehearsal_result(
        mode="sleep_then_drain",
        keepalive_mode="pooled",
        namespace="lane-1",
        run_id="g1-sleep-then-drain-ka",
        image="dr-doom-sample:local",
        old_pod_uid="old-uid",
        wall_start=1_700_000_000.0,
        durations_s={"whole_rehearsal": 24.5},
        client_rows=rows,
        evidence=_sample_evidence("sleep_then_drain", idle_closed=2, conn_close_sent=True),
    )

    assert res["client"]["warmup_sent"] == 2
    assert res["client"]["warmup_completed"] == 2
    assert res["client"]["sent"] == 2
    assert res["client"]["completed"] == 2
    assert res["client"]["failed"] == 0
    assert res["client"]["connection_close_responses_from_old_pod"] == 1
    assert res["server_old_pod"]["idle_connections_closed"] == 2
    assert res["server_old_pod"]["connection_close_sent_count"] == 1
    assert res["reconciliation"]["client_ok_missing_in_old_pod_evidence"] == []
    assert res["reconciliation"]["server_aborted_but_client_ok"] == []


def test_gate1b_keepalive_comparison_passes_when_both_clean_and_pooled_drains() -> None:
    np_rows = [{"id": "long-18s", "status": 200, "pod": "old-np", "conn_hdr": "close", "warmup": False}]
    ka_rows = [
        {"id": "warmup-00", "status": 200, "pod": "old-ka", "conn_hdr": None, "warmup": True},
        {"id": "long-18s", "status": 200, "pod": "old-ka", "conn_hdr": "close", "warmup": False},
    ]

    non_pooled = reconcile_rehearsal_result(
        mode="sleep_then_drain",
        keepalive_mode="non-pooled",
        namespace="lane-1",
        run_id="g1-np",
        image="dr-doom-sample:local",
        old_pod_uid="old-np",
        wall_start=1_700_000_000.0,
        durations_s={"whole_rehearsal": 24.0},
        client_rows=np_rows,
        evidence=_sample_evidence("sleep_then_drain", idle_closed=0, conn_close_sent=True),
    )
    pooled = reconcile_rehearsal_result(
        mode="sleep_then_drain",
        keepalive_mode="pooled",
        namespace="lane-1",
        run_id="g1-ka",
        image="dr-doom-sample:local",
        old_pod_uid="old-ka",
        wall_start=1_700_000_030.0,
        durations_s={"whole_rehearsal": 25.0},
        client_rows=ka_rows,
        evidence=_sample_evidence("sleep_then_drain", idle_closed=3, conn_close_sent=True),
    )

    report = build_keepalive_comparison(non_pooled, pooled)
    assert report["gate"] == "Gate 1b (A06)"
    assert report["keepalive_contract_verified"] is True
    assert report["comparison"]["pooled"]["idle_connections_closed"] == 3
    assert report["comparison"]["pooled"]["connection_close_responses_from_old_pod"] == 1
    assert report["comparison"]["non_pooled"]["reconciliation_clean"] is True


def test_client_script_supports_both_pooled_and_non_pooled_connectors() -> None:
    assert "force_close=False" in CLIENT
    assert "force_close=True" in CLIENT
    assert "keepalive_timeout=60" in CLIENT
    assert "warmup-" in CLIENT


def test_gate1b_comparison_fails_verification_if_sleep_then_drain_has_pooled_disconnects() -> None:
    """Issue #7 #6: 81/85 with pooled ServerDisconnectedError drops must NOT be marked verified."""
    np_rows = [{"id": "long-18s", "status": 200, "pod": "old-np", "conn_hdr": "close", "warmup": False}]
    ka_rows = [
        {"id": "warmup-00", "status": 200, "pod": "old-ka", "conn_hdr": None, "warmup": True},
        {"id": "long-18s", "status": 200, "pod": "old-ka", "conn_hdr": "close", "warmup": False},
        {"id": "short-050", "error": "ServerDisconnectedError", "detail": "closed", "warmup": False},
    ]

    non_pooled = reconcile_rehearsal_result(
        mode="sleep_then_drain",
        keepalive_mode="non-pooled",
        namespace="lane-1",
        run_id="g1-np",
        image="dr-doom-sample:local",
        old_pod_uid="old-np",
        wall_start=1_700_000_000.0,
        durations_s={"whole_rehearsal": 24.0},
        client_rows=np_rows,
        evidence=_sample_evidence("sleep_then_drain", idle_closed=0, conn_close_sent=True),
    )
    pooled = reconcile_rehearsal_result(
        mode="sleep_then_drain",
        keepalive_mode="pooled",
        namespace="lane-1",
        run_id="g1-ka",
        image="dr-doom-sample:local",
        old_pod_uid="old-ka",
        wall_start=1_700_000_030.0,
        durations_s={"whole_rehearsal": 25.0},
        client_rows=ka_rows,
        evidence=_sample_evidence("sleep_then_drain", idle_closed=3, conn_close_sent=True),
    )

    report = build_keepalive_comparison(non_pooled, pooled)
    assert report["long_requests_drained"] is True
    assert report["zero_client_failures"] is False
    assert report["keepalive_contract_verified"] is False


def test_build_live_flip_report_verifies_live_mode_and_revision_change() -> None:
    r1_ev = [
        {
            "event": "shutdown_mode_applied",
            "applied_mode": "prestop_sleep",
            "variant": "control",
            "evaluation_source": "local",
            "cache_revision": "2026-11-26T11:00:00+00:00",
            "exposure_status": "not_in_experiment",
            "fallback_reason": None,
        },
        {"event": "process_exiting"},
    ]
    r2_ev = [
        {
            "event": "shutdown_mode_applied",
            "applied_mode": "sleep_then_drain",
            "variant": "sleep_then_drain",
            "evaluation_source": "local",
            "cache_revision": "2026-11-26T11:02:00+00:00",
            "exposure_status": "not_in_experiment",
            "fallback_reason": None,
        },
        {"event": "process_exiting"},
    ]
    r1 = reconcile_rehearsal_result(
        mode="live-flip",
        keepalive_mode="non-pooled",
        namespace="demo",
        run_id="g1-live-flip-np",
        image="dr-doom-sample:local",
        old_pod_uid="pod-1",
        wall_start=1_700_000_000.0,
        durations_s={"whole_rehearsal": 20.0},
        client_rows=[],
        evidence=r1_ev,
    )
    r2 = reconcile_rehearsal_result(
        mode="live-flip",
        keepalive_mode="non-pooled",
        namespace="demo",
        run_id="g1-live-flip-np",
        image="dr-doom-sample:local",
        old_pod_uid="pod-2",
        wall_start=1_700_000_040.0,
        durations_s={"whole_rehearsal": 25.0},
        client_rows=[],
        evidence=r2_ev,
    )
    report = build_live_flip_report(r1, r2)
    assert report["zero_redeploy"] is True
    assert report["both_evaluated_from_live_local_cache"] is True
    assert report["mode_changed"] is True
    assert report["revision_changed"] is True
    assert report["flag_flip_verified"] is True


def _flip_rollout(uid: str, mode: str, revision: str | None, *, fallback: str | None = None) -> dict:
    return reconcile_rehearsal_result(
        mode="live-flip",
        keepalive_mode="non-pooled",
        namespace="demo",
        run_id="g1-live-flip-np",
        image="dr-doom-sample:local",
        old_pod_uid=uid,
        wall_start=1_700_000_000.0,
        durations_s={"whole_rehearsal": 20.0},
        client_rows=[],
        evidence=[
            {
                "event": "shutdown_mode_applied",
                "applied_mode": mode,
                "variant": mode,
                "evaluation_source": "fallback_local_unavailable" if fallback else "local",
                "cache_revision": revision,
                "exposure_status": "not_in_experiment",
                "fallback_reason": fallback,
            },
            {"event": "process_exiting"},
        ],
    )


def test_live_flip_revision_change_without_mode_change_is_not_verified() -> None:
    # Someone edited the environment, but this identity's applied mode did not change.
    report = build_live_flip_report(
        _flip_rollout("pod-1", "prestop_sleep", "rev-1"),
        _flip_rollout("pod-2", "prestop_sleep", "rev-2"),
    )
    assert report["revision_changed"] is True
    assert report["mode_changed"] is False
    assert report["flag_flip_verified"] is False


def test_live_flip_mode_change_without_new_revision_is_not_verified() -> None:
    report = build_live_flip_report(
        _flip_rollout("pod-1", "prestop_sleep", "rev-1"),
        _flip_rollout("pod-2", "sleep_then_drain", "rev-1"),
    )
    assert report["mode_changed"] is True
    assert report["flag_flip_verified"] is False


def test_live_flip_mode_change_via_fallback_is_not_verified() -> None:
    report = build_live_flip_report(
        _flip_rollout("pod-1", "sleep_then_drain", "rev-1"),
        _flip_rollout("pod-2", "prestop_sleep", None, fallback="local_environment_unavailable"),
    )
    assert report["mode_changed"] is True
    assert report["both_evaluated_from_live_local_cache"] is False
    assert report["flag_flip_verified"] is False
