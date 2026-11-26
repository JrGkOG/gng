"""Gate 1 service-half rehearsal on a real local kind cluster (A05, A10, A11, A12).

One rehearsal:
1. deploy the sample service through A's `deploy.adapter.KubernetesDeploymentAdapter`
   (1 replica, maxSurge 1, maxUnavailable 0, grace 50 s);
2. start an in-cluster client pod that sends a fixed schedule through the ClusterIP Service
   (so kube-proxy endpoint removal is part of what is measured; never port-forward);
3. trigger a graceful rollout and follow the OLD pod's JSONL evidence live
   (`follow_pod_evidence`), because its logs are deleted with the pod;
4. time the rollout (patch ack -> old pod gone AND new pod Ready) and reconcile every client
   outcome with the server evidence.

Modes: `none` (demo baseline), `prestop_sleep`, `sleep_then_drain`, `drain_then_exit` (forced
via FORCE_MODE in `replay` context: lifecycle evidence, not flag evaluation), and `sdk` (C's
adapter in offline mode from a Flagsmith environment document; needs an image built with PR #6).

The client uses aiohttp POST without keep-alive: aiohttp silently retries idempotent requests
(GET) once after a dropped connection, which would hide exactly the drops being measured.

Prerequisites: `deploy/kind_setup.sh` and `deploy/build_image.sh` (image loaded into kind).

Examples (run lanes in parallel to also check lane isolation):
    .venv/bin/python tests/service/rehearse_kind.py --mode none --namespace lane-1
    .venv/bin/python tests/service/rehearse_kind.py --mode sdk --namespace lane-2 \
        --image dr-doom-sample:gate1-pr6 --identity lab-short-0001 \
        --sdk-offline flagsmith_integration/fixtures/environment.lab-short.synthetic.json

Output: one JSON result per run (default `artifacts/gate1-kind-<mode>-<namespace>.json`, git-ignored).
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from kubernetes import client, watch  # noqa: E402

from deploy.adapter import DeploymentRequest, KubernetesDeploymentAdapter, _parse_evidence_line  # noqa: E402

CLIENT = r'''
import asyncio, json, sys, time, aiohttp
URL = sys.argv[1]; SCHEDULE = json.loads(sys.argv[2])
async def one(s, t0, r):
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
    out.update(sent_ms=sent, done_ms=round((time.monotonic() - t0) * 1000), planned_ms=r["dur"])
    print(json.dumps(out), flush=True)
async def main():
    print(json.dumps({"event": "client_start", "wall": time.time()}), flush=True)
    t0 = time.monotonic()
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(force_close=True, limit=0)) as s:
        await asyncio.gather(*(one(s, t0, r) for r in SCHEDULE))
    print(json.dumps({"event": "client_done"}), flush=True)
asyncio.run(main())
'''

ROLLOUT_AT_S = 2.0
# Short requests every 250 ms for 20 s (probe refused/reset connections while endpoints change),
# plus long requests started at 1 s that end at 5/10/15/19/25 s.
SCHEDULE = [{"id": f"short-{i:03d}", "at": i * 250, "dur": 300} for i in range(80)]
SCHEDULE += [{"id": f"long-{d // 1000:02d}s", "at": 1000, "dur": d} for d in (4000, 9000, 14000, 18000, 24000)]


def run(args: argparse.Namespace) -> dict:
    """Execute one rehearsal and return the reconciled result."""
    kube = KubernetesDeploymentAdapter(env_file=None)
    core = kube.core_v1
    ns, mode = args.namespace, args.mode
    run_id = f"g1-{mode.replace('_', '-')}"[:30]
    t_start = time.monotonic()
    wall_start = time.time()

    # B's runner creates and deletes lane namespaces itself and fails if one already exists,
    # so delete any namespace this rehearsal creates.
    try:
        core.read_namespace(ns)
        created_namespace = False
    except client.ApiException as exc:
        if exc.status != 404:
            raise
        created_namespace = True

    if mode == "sdk":
        req = DeploymentRequest(run_id=run_id, namespace=ns, identity=args.identity,
                                traits={"workload_profile": "short_api", "traffic": "simulated"},
                                pinned_image=args.image, run_context="offline", inject_flagsmith_secret=False)
        target = kube.deploy(req, offline_fixture_path=args.sdk_offline, ready_timeout_seconds=120)
    else:
        ctx = "demo" if mode == "none" else "replay"
        req = DeploymentRequest(run_id=run_id, namespace=ns, identity=args.identity,
                                traits={"workload_profile": "long_requests", "traffic": "simulated"},
                                pinned_image=args.image, run_context=ctx, force_mode=mode,
                                inject_flagsmith_secret=False)
        target = kube.deploy(req, ready_timeout_seconds=120)
    t_ready = time.monotonic()

    old_uid = target.pod_uids[0]
    old_name = kube.pod_names_by_uid(ns, run_id)[old_uid]

    # Follow the old pod live. For the SDK run also keep raw lines to see C's policy_decision line.
    evidence: list[dict] = []
    raw_lines: list[str] = []

    def follow() -> None:
        if mode == "sdk":
            for line in watch.Watch().stream(core.read_namespaced_pod_log, name=old_name, namespace=ns,
                                             container="sample-service", follow=True):
                raw_lines.append(line)
                rec = _parse_evidence_line(line)
                if rec:
                    evidence.append(rec)
        else:
            for rec in kube.follow_pod_evidence(ns, old_name):
                evidence.append(rec)

    follower = threading.Thread(target=follow, daemon=True)
    follower.start()

    client_name = f"client-{run_id}"
    core.create_namespaced_pod(ns, client.V1Pod(
        metadata=client.V1ObjectMeta(name=client_name, labels={"app.kubernetes.io/part-of": "dr-doom"}),
        spec=client.V1PodSpec(restart_policy="Never", containers=[client.V1Container(
            name="client", image=args.image, image_pull_policy="Never",
            command=["python", "-c", CLIENT, target.service_target, json.dumps(SCHEDULE)])])))

    # Wait for the client to start, then trigger the rollout ROLLOUT_AT_S later.
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if "client_start" in core.read_namespaced_pod_log(client_name, ns):
                break
        except client.ApiException:
            pass
        time.sleep(0.2)
    time.sleep(ROLLOUT_AT_S)
    patch = kube.trigger_rollout(ns, target.deployment_name, run_id=run_id)

    # Rollout clock: patch ack -> old UID gone AND a new pod Ready.
    new_ready_at = old_gone_at = None
    while time.monotonic() - patch.patch_ack_monotonic < 90:
        pods = core.list_namespaced_pod(ns, label_selector=f"dr-doom.io/run-id={run_id}").items
        uids = {p.metadata.uid for p in pods}
        ready_new = [p for p in pods if p.metadata.uid != old_uid and p.metadata.deletion_timestamp is None
                     and any(c.type == "Ready" and c.status == "True" for c in (p.status.conditions or []))]
        if ready_new and new_ready_at is None:
            new_ready_at = time.monotonic()
        if old_uid not in uids and old_gone_at is None:
            old_gone_at = time.monotonic()
        if new_ready_at and old_gone_at:
            break
        time.sleep(0.25)
    rollout_done = time.monotonic()

    # Wait for the client to finish.
    client_rows: list[dict] = []
    while time.monotonic() - rollout_done < 60:
        log = core.read_namespaced_pod_log(client_name, ns)
        if "client_done" in log:
            client_rows = [json.loads(l) for l in log.splitlines() if l.startswith("{") and '"event"' not in l]
            break
        time.sleep(0.5)
    follower.join(timeout=5)
    t_end = time.monotonic()

    # --- Reconcile ---
    ok = [r for r in client_rows if r.get("status") == 200]
    failed = [r for r in client_rows if r.get("status") != 200]
    fail_kinds: dict[str, int] = {}
    for r in failed:
        k = r.get("error") or f"http_{r.get('status')}"
        fail_kinds[k] = fail_kinds.get(k, 0) + 1
    applied = next((e for e in evidence if e["event"] == "shutdown_mode_applied"), {})
    order = [e["event"] for e in evidence if e["event"] not in ("request_accepted", "request_completed")]
    ev = {e["event"]: e for e in evidence}
    old_completed = {e["request_id"] for e in evidence if e["event"] == "request_completed"
                     and not e.get("aborted") and e.get("http_status") == 200}
    old_aborted = sorted(e["request_id"] for e in evidence if e["event"] == "request_completed" and e.get("aborted"))
    client_ok_from_old = {r["id"] for r in ok if r.get("pod") == old_uid}

    result = {
        "mode": mode, "namespace": ns, "run_id": run_id, "image": args.image,
        "old_pod_uid": old_uid, "wall_start_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall_start)),
        "durations_s": {
            "deploy_to_ready": round(t_ready - t_start, 2),
            "patch_to_new_ready": round(new_ready_at - patch.patch_ack_monotonic, 2) if new_ready_at else None,
            "patch_to_old_gone_and_new_ready": round(max(new_ready_at or 0, old_gone_at or 0) - patch.patch_ack_monotonic, 2)
            if (new_ready_at and old_gone_at) else None,
            "whole_rehearsal": round(t_end - t_start, 2),
        },
        "client": {"sent": len(client_rows), "completed": len(ok), "failed": len(failed), "failure_kinds": fail_kinds,
                   "failed_ids": sorted(r["id"] for r in failed),
                   "long_requests": {r["id"]: (r.get("status") or r.get("error")) for r in client_rows if r["id"].startswith("long")}},
        "server_old_pod": {
            "applied_mode": applied.get("applied_mode"), "variant": applied.get("variant"),
            "evaluation_source": applied.get("evaluation_source"), "exposure_status": applied.get("exposure_status"),
            "fallback_reason": applied.get("fallback_reason"),
            "lifecycle_order": order,
            "prestop_sleep_actual_ms": ev.get("prestop_sleep_completed", {}).get("actual_ms"),
            "drain_actual_ms": ev.get("drain_completed", {}).get("actual_drain_ms"),
            "drain_timed_out": ev.get("drain_completed", {}).get("timed_out"),
            "aborted_request_ids": old_aborted,
            "exit_seen": "process_exiting" in ev,
        },
        "reconciliation": {
            "client_ok_served_by_old_pod": len(client_ok_from_old),
            "client_ok_missing_in_old_pod_evidence": sorted(client_ok_from_old - old_completed),
            "server_aborted_but_client_ok": sorted(set(old_aborted) & {r["id"] for r in ok}),
        },
        "client_rows": client_rows,
    }
    if mode == "sdk":
        result["policy_decision_line_seen"] = any(l.startswith("policy_decision ") for l in raw_lines)

    # Cleanup this rehearsal's resources; delete the namespace too if this run created it.
    try:
        core.delete_namespaced_pod(client_name, ns)
    except client.ApiException:
        pass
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
    ap = argparse.ArgumentParser(description="Gate 1 service-half rehearsal on local kind (A12).")
    ap.add_argument("--mode", required=True,
                    choices=["none", "prestop_sleep", "sleep_then_drain", "drain_then_exit", "sdk"])
    ap.add_argument("--namespace", default="lane-1")
    ap.add_argument("--image", default="dr-doom-sample:local")
    ap.add_argument("--identity", default="svc-long_requests")
    ap.add_argument("--sdk-offline", help="Flagsmith environment document for --mode sdk")
    ap.add_argument("--out", help="Result JSON path (default artifacts/gate1-kind-<mode>-<namespace>.json)")
    args = ap.parse_args()
    if args.mode == "sdk" and not args.sdk_offline:
        ap.error("--mode sdk needs --sdk-offline <environment document>")
    out = Path(args.out or ROOT_DIR / "artifacts" / f"gate1-kind-{args.mode}-{args.namespace}.json")
    result = run(args)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    summary = {k: result[k] for k in ("mode", "namespace", "durations_s", "reconciliation")}
    summary["client"] = {k: result["client"][k] for k in ("sent", "completed", "failed", "failure_kinds")}
    summary["server_old_pod"] = {k: result["server_old_pod"][k] for k in
                                 ("applied_mode", "variant", "evaluation_source", "aborted_request_ids", "lifecycle_order")}
    print(json.dumps(summary, indent=2))
    print(f"full result: {out}")


if __name__ == "__main__":
    main()
