"""Gate 1 & Gate 1b service-half rehearsal on a real local kind cluster (A05, A06, A10, A11, A12).

One rehearsal:
1. deploy the sample service through A's `deploy.adapter.KubernetesDeploymentAdapter`
   (1 replica, maxSurge 1, maxUnavailable 0, grace 50 s);
2. start an in-cluster client pod that sends a fixed schedule through the ClusterIP Service
   (so kube-proxy endpoint removal is part of what is measured; never port-forward);
3. trigger a graceful rollout and follow the OLD pod's JSONL evidence live
   (`follow_pod_evidence`), because its logs are deleted with the pod;
4. time the rollout (patch ack -> old pod gone AND new pod Ready) and reconcile every client
   outcome with the server evidence.

Modes:
- `none` (demo baseline), `prestop_sleep`, `sleep_then_drain`, `drain_then_exit` (forced via
  FORCE_MODE in `replay`/`demo` context: lifecycle evidence, not flag evaluation);
- `sdk` (C's adapter in offline mode from a Flagsmith environment document);
- `live` (single live rollout against Flagsmith using `FLAGSMITH_ENVIRONMENT_KEY` injected as a
  Kubernetes Secret from local git-ignored `.env`, never printed or stored in artifacts);
- `live-flip` (Gate 1 A03/A12 proof: deploys a pod against live Flagsmith, triggers Rollout 1,
  waits for a flag change + 10 s local cache refresh while the replacement pod keeps running,
  then triggers Rollout 2 without redeploying to prove the running pod picks up the flipped flag).

Keep-alive modes (Gate 1b / A06):
- `non-pooled` (default): `aiohttp.TCPConnector(force_close=True, limit=0)` — one TCP connection per request.
- `pooled`: `aiohttp.TCPConnector(force_close=False, limit=0, keepalive_timeout=60)` with a
  pre-rollout warmup burst that establishes warm idle HTTP/1.1 keep-alive connections so we verify
  `Connection: close` on draining responses and `idle_connections_closed` without dropping active work.
- `compare`: runs both `non-pooled` and `pooled` sequentially and emits a Gate 1b comparison report.

The client uses aiohttp POST: aiohttp silently retries idempotent requests (GET) once after a
dropped connection, which would hide exactly the drops being measured.

Prerequisites: `deploy/kind_setup.sh` and `deploy/build_image.sh` (image loaded into kind).

Examples:
    .venv/bin/python tests/service/rehearse_kind.py --mode none --namespace lane-1
    .venv/bin/python tests/service/rehearse_kind.py --mode sleep_then_drain --keepalive compare --namespace lane-1
    .venv/bin/python tests/service/rehearse_kind.py --mode drain_then_exit --keepalive compare --namespace lane-2
    .venv/bin/python tests/service/rehearse_kind.py --mode sdk --namespace lane-2 \
        --image dr-doom-sample:local --identity lab-short-0001 \
        --sdk-offline flagsmith_integration/fixtures/environment.lab-short.synthetic.json
    .venv/bin/python tests/service/rehearse_kind.py --mode live --namespace lane-1 --identity sim-short_api-live-001
    .venv/bin/python tests/service/rehearse_kind.py --mode live-flip --namespace demo --identity sim-short_api-flip-001

Output: one JSON result per run (default `artifacts/gate1-kind-<mode>-<namespace>.json`, git-ignored).
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from kubernetes import client, watch  # noqa: E402

from deploy.adapter import DeploymentRequest, KubernetesDeploymentAdapter, _parse_evidence_line  # noqa: E402

CLIENT = r'''
import asyncio, json, sys, time, aiohttp
URL = sys.argv[1]
SCHEDULE = json.loads(sys.argv[2])
KEEPALIVE = sys.argv[3] if len(sys.argv) > 3 else "non-pooled"
POOLED = KEEPALIVE == "pooled"

async def one(s, t0, r, warmup=False):
    if not warmup:
        await asyncio.sleep(max(0, t0 + r["at"] / 1000 - time.monotonic()))
    sent = round((time.monotonic() - t0) * 1000)
    try:
        # POST: aiohttp silently retries idempotent methods (GET) once after a dropped connection,
        # which would hide exactly the drops being measured. POST is never retried.
        async with s.post(URL + "/work", params={"duration_ms": r["dur"]}, headers={"X-Request-ID": r["id"]},
                         timeout=aiohttp.ClientTimeout(total=45)) as resp:
            await resp.read()
            out = {"id": r["id"], "status": resp.status, "pod": resp.headers.get("X-Pod-UID"),
                   "conn_hdr": resp.headers.get("Connection")}
    except Exception as e:
        out = {"id": r["id"], "error": type(e).__name__, "detail": str(e)[:120]}
    out.update(sent_ms=sent, done_ms=round((time.monotonic() - t0) * 1000), planned_ms=r["dur"], warmup=warmup)
    print(json.dumps(out), flush=True)

async def main():
    connector = (
        aiohttp.TCPConnector(force_close=False, limit=0, keepalive_timeout=60)
        if POOLED
        else aiohttp.TCPConnector(force_close=True, limit=0)
    )
    async with aiohttp.ClientSession(connector=connector) as s:
        if POOLED:
            # Establish warm idle keep-alive sockets to the old pod before traffic + rollout start.
            t_warm = time.monotonic()
            warm_reqs = [{"id": f"warmup-{i:02d}", "at": 0, "dur": 20} for i in range(4)]
            await asyncio.gather(*(one(s, t_warm, r, warmup=True) for r in warm_reqs))
        print(json.dumps({"event": "client_start", "wall": time.time(), "keepalive": KEEPALIVE}), flush=True)
        t0 = time.monotonic()
        await asyncio.gather(*(one(s, t0, r, warmup=False) for r in SCHEDULE))
    print(json.dumps({"event": "client_done", "keepalive": KEEPALIVE}), flush=True)

asyncio.run(main())
'''

ROLLOUT_AT_S = 2.0
# Short requests every 250 ms for 20 s (probe refused/reset connections while endpoints change),
# plus long requests started at 1 s that end at 5/10/15/19/25 s.
SCHEDULE = [{"id": f"short-{i:03d}", "at": i * 250, "dur": 300} for i in range(80)]
SCHEDULE += [{"id": f"long-{d // 1000:02d}s", "at": 1000, "dur": d} for d in (4000, 9000, 14000, 18000, 24000)]

DRAINING_MODES = frozenset({"sleep_then_drain", "drain_then_exit"})


def reconcile_rehearsal_result(
    *,
    mode: str,
    keepalive_mode: str,
    namespace: str,
    run_id: str,
    image: str,
    old_pod_uid: str,
    wall_start: float,
    durations_s: dict[str, Any],
    client_rows: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    raw_lines: list[str] | None = None,
) -> dict[str, Any]:
    """Pure reconciliation helper shared by live kind runs and offline unit tests."""
    warmup_rows = [r for r in client_rows if r.get("warmup")]
    measured_rows = [r for r in client_rows if not r.get("warmup")]

    ok = [r for r in measured_rows if r.get("status") == 200]
    failed = [r for r in measured_rows if r.get("status") != 200]
    fail_kinds: dict[str, int] = {}
    for r in failed:
        k = r.get("error") or f"http_{r.get('status')}"
        fail_kinds[k] = fail_kinds.get(k, 0) + 1

    conn_close_old_pod = [
        r for r in ok
        if r.get("pod") == old_pod_uid and str(r.get("conn_hdr") or "").lower() == "close"
    ]

    applied = next((e for e in evidence if e["event"] == "shutdown_mode_applied"), {})
    order = [e["event"] for e in evidence if e["event"] not in ("request_accepted", "request_completed")]
    ev = {e["event"]: e for e in evidence}
    old_completed = {
        e["request_id"]
        for e in evidence
        if e["event"] == "request_completed" and not e.get("aborted") and e.get("http_status") == 200
    }
    old_aborted = sorted(
        e["request_id"]
        for e in evidence
        if e["event"] == "request_completed" and e.get("aborted")
    )
    conn_close_sent_count = sum(
        1
        for e in evidence
        if e["event"] == "request_completed" and e.get("connection_close_sent") is True
    )
    client_ok_from_old = {r["id"] for r in ok if r.get("pod") == old_pod_uid}
    stop_accepting = ev.get("stop_accepting_started", {})

    result: dict[str, Any] = {
        "mode": mode,
        "keepalive_mode": keepalive_mode,
        "namespace": namespace,
        "run_id": run_id,
        "image": image,
        "old_pod_uid": old_pod_uid,
        "wall_start_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall_start)),
        "durations_s": durations_s,
        "client": {
            "keepalive_mode": keepalive_mode,
            "warmup_sent": len(warmup_rows),
            "warmup_completed": sum(1 for r in warmup_rows if r.get("status") == 200),
            "sent": len(measured_rows),
            "completed": len(ok),
            "failed": len(failed),
            "failure_kinds": fail_kinds,
            "failed_ids": sorted(r["id"] for r in failed),
            "connection_close_responses_from_old_pod": len(conn_close_old_pod),
            "long_requests": {
                r["id"]: (r.get("status") or r.get("error"))
                for r in measured_rows
                if str(r.get("id", "")).startswith("long")
            },
        },
        "server_old_pod": {
            "applied_mode": applied.get("applied_mode"),
            "variant": applied.get("variant"),
            "experiment_id": applied.get("experiment_id"),
            "evaluation_source": applied.get("evaluation_source"),
            "cache_revision": applied.get("cache_revision"),
            "exposure_status": applied.get("exposure_status"),
            "fallback_reason": applied.get("fallback_reason"),
            "lifecycle_order": order,
            "prestop_sleep_actual_ms": ev.get("prestop_sleep_completed", {}).get("actual_ms"),
            "idle_connections_closed": stop_accepting.get("idle_connections_closed"),
            "connection_close_sent_count": conn_close_sent_count,
            "drain_actual_ms": ev.get("drain_completed", {}).get("actual_drain_ms"),
            "drain_timed_out": ev.get("drain_completed", {}).get("timed_out"),
            "aborted_request_ids": old_aborted,
            "policy_flush_duration_ms": ev.get("process_exiting", {}).get("policy_flush_duration_ms"),
            "policy_flush_error": ev.get("process_exiting", {}).get("policy_flush_error"),
            "exit_seen": "process_exiting" in ev,
        },
        "reconciliation": {
            "client_ok_served_by_old_pod": len(client_ok_from_old),
            "client_ok_missing_in_old_pod_evidence": sorted(client_ok_from_old - old_completed),
            "server_aborted_but_client_ok": sorted(set(old_aborted) & {r["id"] for r in ok}),
        },
        "client_rows": measured_rows,
    }
    if mode in ("sdk", "live", "live-flip") and raw_lines is not None:
        result["policy_decision_line_seen"] = any(l.startswith("policy_decision ") for l in raw_lines)
    return result


def build_keepalive_comparison(
    non_pooled: dict[str, Any],
    pooled: dict[str, Any],
) -> dict[str, Any]:
    """Build Gate 1b (A06) pooled vs non-pooled comparison summary."""
    mode = str(pooled.get("mode") or non_pooled.get("mode"))

    def _clean_reconciliation(res: dict[str, Any]) -> bool:
        rec = res.get("reconciliation", {})
        return (
            not rec.get("client_ok_missing_in_old_pod_evidence")
            and not rec.get("server_aborted_but_client_ok")
        )

    def _all_long_ok(res: dict[str, Any]) -> bool:
        longs = res.get("client", {}).get("long_requests", {})
        return bool(longs) and all(v == 200 for v in longs.values())

    def _summarize(res: dict[str, Any]) -> dict[str, Any]:
        return {
            "keepalive_mode": res.get("keepalive_mode"),
            "durations_s": res.get("durations_s"),
            "client_sent": res["client"]["sent"],
            "client_completed": res["client"]["completed"],
            "client_failed": res["client"]["failed"],
            "failure_kinds": res["client"]["failure_kinds"],
            "long_requests": res["client"]["long_requests"],
            "connection_close_responses_from_old_pod": res["client"]["connection_close_responses_from_old_pod"],
            "idle_connections_closed": res["server_old_pod"]["idle_connections_closed"],
            "connection_close_sent_count": res["server_old_pod"]["connection_close_sent_count"],
            "reconciliation_clean": _clean_reconciliation(res),
        }

    draining = mode in DRAINING_MODES
    pooled_conn_close_seen = (
        pooled["client"]["connection_close_responses_from_old_pod"] > 0
        or pooled["server_old_pod"]["connection_close_sent_count"] > 0
    )
    pooled_idle_recorded = isinstance(pooled["server_old_pod"].get("idle_connections_closed"), int)
    long_drained = _all_long_ok(non_pooled) and _all_long_ok(pooled)
    zero_client_failures = (
        non_pooled["client"]["failed"] == 0 and pooled["client"]["failed"] == 0
    )
    # For `sleep_then_drain`, zero client drops across BOTH non-pooled and pooled clients is
    # required (catches keep-alive FIN/ServerDisconnectedError races before SIGTERM).
    # For `drain_then_exit`, short requests arriving during kube-proxy's ~1s propagation window
    # may be refused, so long_drained + Connection: close + clean reconciliation are checked while
    # still surfacing `zero_client_failures` explicitly.
    require_zero_failures = mode == "sleep_then_drain"

    verified = (
        _clean_reconciliation(non_pooled)
        and _clean_reconciliation(pooled)
        and (
            (not draining)
            or (
                long_drained
                and pooled_conn_close_seen
                and pooled_idle_recorded
                and (not require_zero_failures or zero_client_failures)
            )
        )
    )

    return {
        "schema_version": 1,
        "gate": "Gate 1b (A06)",
        "mode": mode,
        "namespace": pooled.get("namespace"),
        "keepalive_contract_verified": verified,
        "long_requests_drained": long_drained,
        "zero_client_failures": zero_client_failures,
        "comparison": {
            "non_pooled": _summarize(non_pooled),
            "pooled": _summarize(pooled),
        },
        "runs": {
            "non_pooled": non_pooled,
            "pooled": pooled,
        },
    }


def build_live_flip_report(
    rollout_1: dict[str, Any],
    rollout_2: dict[str, Any],
) -> dict[str, Any]:
    """Build Gate 1 (A03/A12) live Flagsmith flag-flip proof summary from two sequential rollouts."""
    r1_srv = rollout_1["server_old_pod"]
    r2_srv = rollout_2["server_old_pod"]
    mode_changed = (
        r1_srv.get("applied_mode") is not None
        and r2_srv.get("applied_mode") is not None
        and r1_srv.get("applied_mode") != r2_srv.get("applied_mode")
    )
    revision_changed = (
        r1_srv.get("cache_revision") is not None
        and r2_srv.get("cache_revision") is not None
        and r1_srv.get("cache_revision") != r2_srv.get("cache_revision")
    )
    both_live_local = (
        r1_srv.get("evaluation_source") == "local"
        and r2_srv.get("evaluation_source") == "local"
        and r1_srv.get("fallback_reason") is None
        and r2_srv.get("fallback_reason") is None
    )
    return {
        "schema_version": 1,
        "gate": "Gate 1 (A03, A12)",
        "scenario": "live_flagsmith_flag_flip_next_rollout",
        "namespace": rollout_1.get("namespace"),
        "zero_redeploy": True,
        "both_evaluated_from_live_local_cache": both_live_local,
        "mode_changed": mode_changed,
        "revision_changed": revision_changed,
        # A03 proof needs the applied mode itself to change on the next rollout. A new
        # cache revision alone only shows the environment was edited (any flag, any
        # identity), so it must not count as a verified flip on its own.
        "flag_flip_verified": both_live_local and mode_changed and revision_changed,
        "rollout_1": {
            "old_pod_uid": rollout_1.get("old_pod_uid"),
            "applied_mode": r1_srv.get("applied_mode"),
            "variant": r1_srv.get("variant"),
            "cache_revision": r1_srv.get("cache_revision"),
            "evaluation_source": r1_srv.get("evaluation_source"),
            "exposure_status": r1_srv.get("exposure_status"),
            "fallback_reason": r1_srv.get("fallback_reason"),
            "client_completed": rollout_1["client"]["completed"],
            "client_failed": rollout_1["client"]["failed"],
            "durations_s": rollout_1["durations_s"],
        },
        "rollout_2": {
            "old_pod_uid": rollout_2.get("old_pod_uid"),
            "applied_mode": r2_srv.get("applied_mode"),
            "variant": r2_srv.get("variant"),
            "cache_revision": r2_srv.get("cache_revision"),
            "evaluation_source": r2_srv.get("evaluation_source"),
            "exposure_status": r2_srv.get("exposure_status"),
            "fallback_reason": r2_srv.get("fallback_reason"),
            "client_completed": rollout_2["client"]["completed"],
            "client_failed": rollout_2["client"]["failed"],
            "durations_s": rollout_2["durations_s"],
        },
        "runs": {
            "rollout_1": rollout_1,
            "rollout_2": rollout_2,
        },
    }


def _execute_rollout_phase(
    *,
    kube: KubernetesDeploymentAdapter,
    ns: str,
    run_id: str,
    deployment_name: str,
    service_target: str,
    image: str,
    mode: str,
    keepalive_mode: str,
    old_uid: str,
    phase_tag: str,
    deploy_to_ready_s: float,
) -> tuple[dict[str, Any], str | None]:
    """Run one client traffic + rollout + old-pod live log follow phase on an already-deployed Deployment."""
    core = kube.core_v1
    t_phase_start = time.monotonic()
    wall_start = time.time()
    old_name = kube.pod_names_by_uid(ns, run_id)[old_uid]

    evidence: list[dict[str, Any]] = []
    raw_lines: list[str] = []
    capture_raw = mode in ("sdk", "live", "live-flip")

    def follow() -> None:
        if capture_raw:
            for line in watch.Watch().stream(
                core.read_namespaced_pod_log,
                name=old_name,
                namespace=ns,
                container="sample-service",
                follow=True,
            ):
                raw_lines.append(line)
                rec = _parse_evidence_line(line)
                if rec:
                    evidence.append(rec)
        else:
            for rec in kube.follow_pod_evidence(ns, old_name):
                evidence.append(rec)

    follower = threading.Thread(target=follow, daemon=True)
    follower.start()

    client_name = f"client-{run_id}-{phase_tag}"[:63].rstrip("-")
    core.create_namespaced_pod(
        ns,
        client.V1Pod(
            metadata=client.V1ObjectMeta(name=client_name, labels={"app.kubernetes.io/part-of": "dr-doom"}),
            spec=client.V1PodSpec(
                restart_policy="Never",
                containers=[
                    client.V1Container(
                        name="client",
                        image=image,
                        image_pull_policy="Never",
                        command=["python", "-c", CLIENT, service_target, json.dumps(SCHEDULE), keepalive_mode],
                    )
                ],
            ),
        ),
    )

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if "client_start" in core.read_namespaced_pod_log(client_name, ns):
                break
        except client.ApiException:
            pass
        time.sleep(0.2)
    time.sleep(ROLLOUT_AT_S)
    patch = kube.trigger_rollout(ns, deployment_name, run_id=run_id)

    new_ready_at = old_gone_at = None
    new_pod_uid: str | None = None
    while time.monotonic() - patch.patch_ack_monotonic < 90:
        pods = core.list_namespaced_pod(ns, label_selector=f"dr-doom.io/run-id={run_id}").items
        uids = {p.metadata.uid for p in pods}
        ready_new = [
            p
            for p in pods
            if p.metadata.uid != old_uid
            and p.metadata.deletion_timestamp is None
            and any(c.type == "Ready" and c.status == "True" for c in (p.status.conditions or []))
        ]
        if ready_new and new_ready_at is None:
            new_ready_at = time.monotonic()
            new_pod_uid = ready_new[0].metadata.uid
        if old_uid not in uids and old_gone_at is None:
            old_gone_at = time.monotonic()
        if new_ready_at and old_gone_at:
            break
        time.sleep(0.25)
    rollout_done = time.monotonic()

    client_rows: list[dict[str, Any]] = []
    while time.monotonic() - rollout_done < 60:
        log = core.read_namespaced_pod_log(client_name, ns)
        if "client_done" in log:
            client_rows = [json.loads(l) for l in log.splitlines() if l.startswith("{") and '"event"' not in l]
            break
        time.sleep(0.5)
    follower.join(timeout=5)
    t_end = time.monotonic()

    try:
        core.delete_namespaced_pod(client_name, ns)
    except client.ApiException:
        pass

    durations_s = {
        "deploy_to_ready": round(deploy_to_ready_s, 2),
        "patch_to_new_ready": round(new_ready_at - patch.patch_ack_monotonic, 2) if new_ready_at else None,
        "patch_to_old_gone_and_new_ready": round(max(new_ready_at or 0, old_gone_at or 0) - patch.patch_ack_monotonic, 2)
        if (new_ready_at and old_gone_at)
        else None,
        "whole_rehearsal": round(t_end - t_phase_start + deploy_to_ready_s, 2),
    }

    result = reconcile_rehearsal_result(
        mode=mode,
        keepalive_mode=keepalive_mode,
        namespace=ns,
        run_id=run_id,
        image=image,
        old_pod_uid=old_uid,
        wall_start=wall_start,
        durations_s=durations_s,
        client_rows=client_rows,
        evidence=evidence,
        raw_lines=raw_lines if capture_raw else None,
    )
    return result, new_pod_uid


def run(args: argparse.Namespace, *, keepalive_override: str | None = None) -> dict[str, Any]:
    """Execute one rehearsal (or two sequential rollouts for --mode live-flip) and return reconciled evidence."""
    is_live = args.mode in ("live", "live-flip")
    env_file = getattr(args, "env_file", ".env") if is_live else None
    kube = KubernetesDeploymentAdapter(env_file=env_file)
    core = kube.core_v1
    ns, mode = args.namespace, args.mode
    keepalive_mode = keepalive_override or args.keepalive
    ka_tag = "ka" if keepalive_mode == "pooled" else "np"
    run_id = f"g1-{mode.replace('_', '-')}-{ka_tag}"[:30].rstrip("-")
    t_start = time.monotonic()

    # B's runner creates and deletes lane namespaces itself and fails if one already exists,
    # so delete any namespace this rehearsal creates.
    try:
        core.read_namespace(ns)
        created_namespace = False
    except client.ApiException as exc:
        if exc.status != 404:
            raise
        created_namespace = True

    try:
        if mode == "sdk":
            req = DeploymentRequest(
                run_id=run_id,
                namespace=ns,
                identity=args.identity,
                traits={"workload_profile": "short_api", "traffic": "simulated"},
                pinned_image=args.image,
                run_context="offline",
                inject_flagsmith_secret=False,
            )
            target = kube.deploy(req, offline_fixture_path=args.sdk_offline, ready_timeout_seconds=120)
        elif is_live:
            run_ctx = getattr(args, "run_context", "lab")
            req = DeploymentRequest(
                run_id=run_id,
                namespace=ns,
                identity=args.identity,
                traits={"workload_profile": "long_requests", "traffic": "simulated"},
                pinned_image=args.image,
                run_context=run_ctx,
                inject_flagsmith_secret=True,
            )
            target = kube.deploy(req, ready_timeout_seconds=120)
        else:
            ctx = "demo" if mode == "none" else "replay"
            req = DeploymentRequest(
                run_id=run_id,
                namespace=ns,
                identity=args.identity,
                traits={"workload_profile": "long_requests", "traffic": "simulated"},
                pinned_image=args.image,
                run_context=ctx,
                force_mode=mode,
                inject_flagsmith_secret=False,
            )
            target = kube.deploy(req, ready_timeout_seconds=120)
        deploy_to_ready_s = time.monotonic() - t_start

        first_result, replacement_uid = _execute_rollout_phase(
            kube=kube,
            ns=ns,
            run_id=run_id,
            deployment_name=target.deployment_name,
            service_target=target.service_target,
            image=args.image,
            mode=mode,
            keepalive_mode=keepalive_mode,
            old_uid=target.pod_uids[0],
            phase_tag="r1",
            deploy_to_ready_s=deploy_to_ready_s,
        )

        if mode != "live-flip":
            result = first_result
        else:
            if not replacement_uid:
                raise RuntimeError("Rollout 1 did not produce a Ready replacement pod for live-flip Rollout 2")
            wait_s = float(getattr(args, "flip_wait_seconds", 15.0))
            if getattr(args, "prompt_before_flip", False):
                input(
                    f"\n[live-flip] Rollout 1 applied_mode={first_result['server_old_pod']['applied_mode']!r} "
                    f"(rev={first_result['server_old_pod']['cache_revision']}).\n"
                    f"Now flip the Flagsmith flag for the running pod ({replacement_uid}) so THIS identity "
                    f"({args.identity}) gets a different shutdown_mode (an identity override is the reliable way; "
                    "editing the control value may not move an identity bucketed into another variant). "
                    "Wait >=10s for refresh, then press Enter to trigger Rollout 2 without redeploying... "
                )
            elif wait_s > 0:
                print(
                    f"[live-flip] Rollout 1 complete (applied_mode={first_result['server_old_pod']['applied_mode']!r}). "
                    f"Waiting {wait_s:.0f}s for Flagsmith flag flip + local cache refresh on running pod {replacement_uid}...",
                    flush=True,
                )
                time.sleep(wait_s)

            second_result, _ = _execute_rollout_phase(
                kube=kube,
                ns=ns,
                run_id=run_id,
                deployment_name=target.deployment_name,
                service_target=target.service_target,
                image=args.image,
                mode=mode,
                keepalive_mode=keepalive_mode,
                old_uid=replacement_uid,
                phase_tag="r2",
                deploy_to_ready_s=0.0,
            )
            result = build_live_flip_report(first_result, second_result)
    finally:
        kube.cleanup_run(ns, run_id)
        if created_namespace:
            kube.delete_namespace(ns)
            gone_by = time.monotonic() + 90
            while time.monotonic() < gone_by:
                try:
                    core.read_namespace(ns)
                except client.ApiException as exc:
                    if exc.status == 404:
                        break
                    raise
                time.sleep(1)

    result["namespace_created_and_deleted"] = created_namespace
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description="Gate 1 & Gate 1b service-half rehearsal on local kind (A03, A06, A12).")
    ap.add_argument(
        "--mode",
        required=True,
        choices=["none", "prestop_sleep", "sleep_then_drain", "drain_then_exit", "sdk", "live", "live-flip"],
    )
    ap.add_argument("--keepalive", default="non-pooled", choices=["non-pooled", "pooled", "compare"],
                    help="HTTP/1.1 client connection policy (use 'compare' for Gate 1b pooled vs non-pooled proof)")
    ap.add_argument("--namespace", default="lane-1")
    ap.add_argument("--image", default="dr-doom-sample:local")
    ap.add_argument("--identity", default="svc-long_requests")
    ap.add_argument("--sdk-offline", help="Flagsmith environment document for --mode sdk")
    ap.add_argument("--env-file", default=".env", help="Local git-ignored .env file for --mode live / live-flip")
    ap.add_argument("--run-context", default="lab", choices=["lab", "demo"], help="Run context for live modes")
    ap.add_argument("--flip-wait-seconds", type=float, default=15.0,
                    help="Seconds to wait between Rollout 1 and Rollout 2 in --mode live-flip (10s SDK refresh + margin)")
    ap.add_argument("--prompt-before-flip", action="store_true",
                    help="Pause for Enter between Rollout 1 and Rollout 2 in --mode live-flip")
    ap.add_argument("--out", help="Result JSON path")
    args = ap.parse_args()
    if args.mode == "sdk" and not args.sdk_offline:
        ap.error("--mode sdk needs --sdk-offline <environment document>")

    if args.keepalive == "compare":
        if args.mode == "live-flip":
            ap.error("--keepalive compare cannot be combined with --mode live-flip")
        out = Path(args.out or ROOT_DIR / "artifacts" / f"gate1b-keepalive-compare-{args.mode}-{args.namespace}.json")
        non_pooled = run(args, keepalive_override="non-pooled")
        pooled = run(args, keepalive_override="pooled")
        report = build_keepalive_comparison(non_pooled, pooled)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({
            k: report[k]
            for k in (
                "gate",
                "mode",
                "namespace",
                "keepalive_contract_verified",
                "long_requests_drained",
                "zero_client_failures",
                "comparison",
            )
        }, indent=2))
        print(f"full result: {out}")
        return

    suffix = f"-{args.keepalive}" if args.keepalive != "non-pooled" else ""
    out = Path(args.out or ROOT_DIR / "artifacts" / f"gate1-kind-{args.mode}{suffix}-{args.namespace}.json")
    result = run(args)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if args.mode == "live-flip":
        summary = {
            k: result[k]
            for k in (
                "gate",
                "scenario",
                "namespace",
                "zero_redeploy",
                "both_evaluated_from_live_local_cache",
                "mode_changed",
                "revision_changed",
                "flag_flip_verified",
                "rollout_1",
                "rollout_2",
            )
        }
        print(json.dumps(summary, indent=2))
        print(f"full result: {out}")
        return

    summary = {k: result[k] for k in ("mode", "keepalive_mode", "namespace", "durations_s", "reconciliation")}
    summary["client"] = {
        k: result["client"][k]
        for k in ("keepalive_mode", "sent", "completed", "failed", "failure_kinds", "connection_close_responses_from_old_pod")
    }
    summary["server_old_pod"] = {
        k: result["server_old_pod"][k]
        for k in (
            "applied_mode",
            "variant",
            "experiment_id",
            "evaluation_source",
            "cache_revision",
            "exposure_status",
            "fallback_reason",
            "idle_connections_closed",
            "connection_close_sent_count",
            "aborted_request_ids",
            "lifecycle_order",
        )
    }
    print(json.dumps(summary, indent=2))
    print(f"full result: {out}")


if __name__ == "__main__":
    main()
