"""`doom inspect` (#22): read-only rollout readiness and configuration report.

Reads one Deployment and (optionally) one Service with GET calls only. Never loads Flagsmith,
never writes to the cluster. Every finding names the resource and the exact field behind it.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from typing import Any

SCHEMA = "doom.inspect/v1"
DEFAULT_GRACE_SECONDS = 30  # Kubernetes default when terminationGracePeriodSeconds is unset


@dataclass
class Finding:
    severity: str  # "error" | "warning" | "info"
    resource: str  # e.g. "deployment/sample" or "service/svc"
    field: str  # JSON path of the field behind the finding
    message: str
    value: Any = None


@dataclass
class Report:
    target: dict[str, Any]
    settings: dict[str, Any] = field(default_factory=dict)
    containers: list[dict[str, Any]] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        counts = {s: sum(f.severity == s for f in self.findings) for s in ("error", "warning", "info")}
        return {"schema": SCHEMA, "status": "ok", "target": self.target, "settings": self.settings,
                "containers": self.containers, "counts": counts, "findings": [asdict(f) for f in self.findings]}


def _get(obj: Any, *path: str, default: Any = None) -> Any:
    for key in path:
        if not isinstance(obj, dict) or key not in obj:
            return default
        obj = obj[key]
    return obj


def _hook_summary(handler: dict[str, Any] | None) -> tuple[str, float | None]:
    """Return (kind, known_seconds). Only a sleep action has a known duration."""
    if not handler:
        return "none", 0.0
    if "sleep" in handler:
        return "sleep", float(_get(handler, "sleep", "seconds", default=0))
    if "httpGet" in handler:
        return f"httpGet {_get(handler, 'httpGet', 'path', default='/')}", None
    if "exec" in handler:
        return "exec " + " ".join(map(str, _get(handler, "exec", "command", default=[]))), None
    if "tcpSocket" in handler:
        return "tcpSocket", None
    return "unknown", None


def _scaled(value: Any, replicas: int, round_up: bool) -> int:
    """Resolve an int-or-percent rollout budget to pods, as Kubernetes does (surge rounds up, unavailable down)."""
    if isinstance(value, str) and value.endswith("%"):
        exact = float(value[:-1]) * replicas / 100
        return math.ceil(exact) if round_up else math.floor(exact)
    return int(value)


def effective_budget(surge: Any, unavailable: Any, replicas: int) -> tuple[int, int]:
    """Pods the rollout may add and remove. If both resolve to 0, Kubernetes allows 1 unavailable."""
    s, u = _scaled(surge, replicas, True), _scaled(unavailable, replicas, False)
    if s == 0 and u == 0:
        u = 1
    return s, u


def analyze(deployment: dict[str, Any], service: dict[str, Any] | None) -> Report:
    """Pure analysis of a Deployment (and Service) as plain dicts, in Kubernetes camelCase."""
    dname = _get(deployment, "metadata", "name", default="?")
    dres = f"deployment/{dname}"
    report = Report(target={"namespace": _get(deployment, "metadata", "namespace"), "deployment": dname,
                            "service": _get(service, "metadata", "name") if service else None})
    add = report.findings.append
    spec = deployment.get("spec", {})
    pod = _get(spec, "template", "spec", default={})

    replicas = spec.get("replicas", 1)
    strategy = _get(spec, "strategy", "type", default="RollingUpdate")
    surge = _get(spec, "strategy", "rollingUpdate", "maxSurge", default="25%")
    unavailable = _get(spec, "strategy", "rollingUpdate", "maxUnavailable", default="25%")
    grace = pod.get("terminationGracePeriodSeconds")
    grace_eff = DEFAULT_GRACE_SECONDS if grace is None else grace
    report.settings = {"replicas": replicas, "strategy": strategy, "maxSurge": surge, "maxUnavailable": unavailable,
                       "terminationGracePeriodSeconds": grace, "effectiveGraceSeconds": grace_eff}

    if strategy != "RollingUpdate":
        add(Finding("warning", dres, "spec.strategy.type",
                    f"strategy {strategy} is outside the supported checks: every old pod stops before new ones start",
                    strategy))
    else:
        surge_pods, unavailable_pods = effective_budget(surge, unavailable, replicas)
        report.settings.update(effectiveMaxSurge=surge_pods, effectiveMaxUnavailable=unavailable_pods)
        if unavailable_pods > 0:
            sev = "error" if unavailable_pods >= replicas else "warning"
            add(Finding(sev, dres, "spec.strategy.rollingUpdate.maxUnavailable",
                        f"up to {unavailable_pods} of {replicas} old pod(s) may stop before replacements are Ready; "
                        "set maxUnavailable: 0 to keep capacity", unavailable))
    if grace is None:
        add(Finding("info", dres, "spec.template.spec.terminationGracePeriodSeconds",
                    f"not set; Kubernetes uses the default {DEFAULT_GRACE_SECONDS} s", None))

    for i, c in enumerate(pod.get("containers", [])):
        base = f"spec.template.spec.containers[{i}]"
        name = c.get("name", f"#{i}")
        ready = c.get("readinessProbe")
        kind, secs = _hook_summary(_get(c, "lifecycle", "preStop"))
        report.containers.append({"name": name, "readinessProbe": bool(ready),
                                  "readinessPath": _get(ready, "httpGet", "path") if ready else None,
                                  "preStop": kind, "preStopKnownSeconds": secs})
        if not ready:
            add(Finding("error", dres, f"{base}.readinessProbe",
                        f"container {name} has no readiness probe: traffic can reach it before it is ready and "
                        "there is no signal to stop routing during shutdown", None))
        if kind == "none":
            add(Finding("warning", dres, f"{base}.lifecycle.preStop",
                        f"container {name} has no preStop hook: it gets SIGTERM while endpoints may still route to it",
                        None))
        elif secs is None:
            add(Finding("info", dres, f"{base}.lifecycle.preStop",
                        f"container {name} preStop is '{kind}': its execution time is unknown, so the grace budget "
                        "cannot be checked statically", kind))
        elif secs >= grace_eff:
            add(Finding("error", dres, f"{base}.lifecycle.preStop.sleep.seconds",
                        f"preStop sleeps {secs:g} s but the grace period is {grace_eff} s: the pod is killed before "
                        "it can drain", secs))

    if service is not None:
        sres = f"service/{_get(service, 'metadata', 'name', default='?')}"
        selector = _get(service, "spec", "selector")
        labels = _get(spec, "template", "metadata", "labels", default={}) or {}
        if not selector:
            add(Finding("warning", sres, "spec.selector",
                        "selectorless Service: endpoints are managed by hand, so rollout endpoint checks do not apply",
                        None))
        else:
            missing = {k: v for k, v in selector.items() if labels.get(k) != v}
            report.settings["serviceSelector"] = selector
            report.settings["selectorMatches"] = not missing
            if missing:
                add(Finding("error", sres, "spec.selector",
                            f"selector does not match the Deployment pod-template labels "
                            f"(spec.template.metadata.labels): {missing} not found; the Service routes to no new pods",
                            missing))
    return report


def render_text(r: Report) -> str:
    s = r.settings
    lines = [f"doom inspect · {r.target['namespace']}/{r.target['deployment']}"
             + (f" · service {r.target['service']}" if r.target.get("service") else ""), ""]
    lines.append(f"  replicas {s['replicas']} · strategy {s['strategy']} · maxSurge {s['maxSurge']} · "
                 f"maxUnavailable {s['maxUnavailable']} · grace {s['effectiveGraceSeconds']} s"
                 + ("" if s["terminationGracePeriodSeconds"] is not None else " (default)"))
    if "selectorMatches" in s:
        lines.append(f"  service selector {s['serviceSelector']} · matches pod labels: {'yes' if s['selectorMatches'] else 'NO'}")
    for c in r.containers:
        secs = c["preStopKnownSeconds"]
        lines.append(f"  container {c['name']}: readiness {'yes (' + str(c['readinessPath']) + ')' if c['readinessProbe'] else 'NO'}"
                     f" · preStop {c['preStop']}" + ("" if secs is None else f" ({secs:g} s)" if secs else "")
                     + (" · duration unknown" if secs is None else ""))
    lines.append("")
    if not r.findings:
        lines.append("  no findings: rollout configuration looks safe for the supported checks")
    for f in sorted(r.findings, key=lambda f: ("error", "warning", "info").index(f.severity)):
        lines.append(f"  [{f.severity.upper()}] {f.resource} {f.field}")
        lines.append(f"      {f.message}" + ("" if f.value is None else f" (value: {f.value})"))
    return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    from doom.cli import add_output_arguments, add_target_arguments
    add_target_arguments(parser, context_required=True)  # #22: never fall back to the current context
    add_output_arguments(parser)
    parser.add_argument("--fail-on", choices=("error", "warning"),
                        help="exit 1 if any finding is at least this severe (for CI)")


def _error(args: argparse.Namespace, code: int, kind: str, message: str) -> int:
    if args.json:
        print(json.dumps({"schema": SCHEMA, "status": kind, "message": message}))
    else:
        print(f"doom inspect: {message}", file=sys.stderr)
    return code


def fetch(context: str | None, namespace: str, deployment: str, service: str | None):
    """GET the objects and return plain dicts. Read-only."""
    from kubernetes import client, config  # imported here so --help works without a cluster
    config.load_kube_config(context=context)
    api = client.ApiClient()
    dep = client.AppsV1Api(api).read_namespaced_deployment(deployment, namespace)
    svc = client.CoreV1Api(api).read_namespaced_service(service, namespace) if service else None
    return api.sanitize_for_serialization(dep), (api.sanitize_for_serialization(svc) if svc else None)


def run_command(args: argparse.Namespace) -> int:
    try:
        from kubernetes.client.exceptions import ApiException
        from kubernetes.config.config_exception import ConfigException
    except ModuleNotFoundError:
        return _error(args, 2, "error", "the kubernetes package is missing; run `make setup`")
    try:
        dep, svc = fetch(args.context, args.namespace, args.deployment, args.service)
    except ConfigException as exc:
        return _error(args, 2, "error", f"cannot load kubeconfig context {args.context or '(current)'}: {exc}")
    except ApiException as exc:
        if exc.status == 403:
            return _error(args, 3, "forbidden", f"forbidden: this identity needs 'get' on deployments.apps and services "
                          f"in namespace {args.namespace}")
        if exc.status == 404:
            what = f"deployment/{args.deployment}" + (f" or service/{args.service}" if args.service else "")
            return _error(args, 4, "not_found", f"not found: {what} in namespace {args.namespace}")
        return _error(args, 2, "error", f"Kubernetes API error {exc.status}: {exc.reason}")
    report = analyze(dep, svc)
    print(json.dumps(report.to_json(), indent=2) if args.json else render_text(report))
    if args.fail_on:
        bad = ("error",) if args.fail_on == "error" else ("error", "warning")
        if any(f.severity in bad for f in report.findings):
            return 1
    return 0
