import copy
import json

import pytest
from kubernetes.client.exceptions import ApiException

from deploy.adapter import DeploymentRequest
from deploy.manifests import build_deployment_manifest, build_service_manifest
from doom import cli
from doom import inspect as di


def healthy():
    req = DeploymentRequest(run_id="t1", namespace="lane-1", identity="sim-t1", traits={"profile": "short_api"})
    return build_deployment_manifest(req), build_service_manifest(req)


def severities(report, field_part):
    return [f.severity for f in report.findings if field_part in f.field]


def test_healthy_target_reports_settings_and_no_errors():
    dep, svc = healthy()
    r = di.analyze(dep, svc)
    assert not [f for f in r.findings if f.severity == "error"]
    assert r.settings["replicas"] == 1
    assert r.settings["maxUnavailable"] == 0
    assert r.settings["terminationGracePeriodSeconds"] == 50
    assert r.settings["selectorMatches"] is True
    c = r.containers[0]
    assert c["readinessProbe"] is True and c["preStop"].startswith("httpGet")
    assert c["preStopKnownSeconds"] is None  # arbitrary hook: duration unknown, not guessed
    assert any("execution time is unknown" in f.message for f in r.findings)


def test_mismatched_selector_is_an_error_naming_the_field():
    dep, svc = healthy()
    svc["spec"]["selector"] = {"app": "someone-else"}
    r = di.analyze(dep, svc)
    f = next(f for f in r.findings if f.field == "spec.selector")
    assert f.severity == "error" and f.resource.startswith("service/")
    assert r.settings["selectorMatches"] is False


def test_missing_readiness_probe_is_an_error():
    dep, svc = healthy()
    del dep["spec"]["template"]["spec"]["containers"][0]["readinessProbe"]
    r = di.analyze(dep, svc)
    assert severities(r, "containers[0].readinessProbe") == ["error"]


def test_selectorless_service_is_flagged():
    dep, svc = healthy()
    svc["spec"].pop("selector")
    r = di.analyze(dep, svc)
    assert severities(r, "spec.selector") == ["warning"]
    assert "selectorMatches" not in r.settings


def test_recreate_and_unavailable_and_sleep_beyond_grace():
    dep, _ = healthy()
    d = copy.deepcopy(dep)
    d["spec"]["strategy"] = {"type": "Recreate"}
    assert "outside the supported checks" in di.analyze(d, None).findings[0].message
    d = copy.deepcopy(dep)
    d["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"] = 1
    assert severities(di.analyze(d, None), "maxUnavailable") == ["error"]  # 1 replica: capacity drops to 0
    d = copy.deepcopy(dep)
    d["spec"]["template"]["spec"]["containers"][0]["lifecycle"]["preStop"] = {"sleep": {"seconds": 60}}
    assert severities(di.analyze(d, None), "preStop.sleep.seconds") == ["error"]


def test_json_is_versioned():
    dep, svc = healthy()
    out = di.analyze(dep, svc).to_json()
    assert out["schema"] == "doom.inspect/v1" and out["status"] == "ok"
    json.dumps(out)


def run_cli(monkeypatch, capsys, argv, fetch):
    monkeypatch.setattr(di, "fetch", fetch)
    code = cli.main(argv)
    return code, capsys.readouterr()


def test_cli_success_text_and_fail_on(monkeypatch, capsys):
    dep, svc = healthy()
    svc["spec"]["selector"] = {"app": "nope"}
    code, out = run_cli(monkeypatch, capsys, ["inspect", "--context", "kind-test", "-n", "lane-1", "-d", "sample-t1", "-s", "svc-t1"], lambda *a: (dep, svc))
    assert code == 0 and "[ERROR] service/" in out.out
    code, _ = run_cli(monkeypatch, capsys, ["inspect", "--context", "kind-test", "-n", "lane-1", "-d", "sample-t1", "-s", "svc-t1", "--fail-on", "error"], lambda *a: (dep, svc))
    assert code == 1


@pytest.mark.parametrize("status,code,kind", [(403, 3, "forbidden"), (404, 4, "not_found")])
def test_cli_distinguishes_forbidden_and_missing(monkeypatch, capsys, status, code, kind):
    def boom(*a):
        raise ApiException(status=status, reason="x")
    got, out = run_cli(monkeypatch, capsys, ["inspect", "--context", "kind-test", "-n", "lane-1", "-d", "x", "--json"], boom)
    assert got == code and json.loads(out.out)["status"] == kind


def test_help_and_missing_commands(capsys, monkeypatch):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0 and "inspect" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["inspect", "--help"])
    # A command whose module is not on this branch yet points to its issue instead of crashing.
    monkeypatch.setattr(cli, "COMMANDS", cli.COMMANDS + (cli.Command("later", "doom.not_built_yet", "x", "#99"),))
    assert cli.main(["later"]) == 2
    assert "#99" in capsys.readouterr().err


def test_inspect_requires_explicit_context_before_touching_kubeconfig(monkeypatch, capsys):
    def must_not_run(*a):
        raise AssertionError("fetch must not run without --context")
    monkeypatch.setattr(di, "fetch", must_not_run)
    with pytest.raises(SystemExit) as e:
        cli.main(["inspect", "-n", "lane-1", "-d", "x"])
    assert e.value.code == 2 and "--context" in capsys.readouterr().err


@pytest.mark.parametrize("replicas,surge,unavailable,expected", [
    (1, "25%", "25%", []),          # Kubernetes rounds 0.25 pods down to 0 unavailable, surge up to 1
    (1, 1, 1, ["error"]),           # a real budget of 1 on 1 replica drops capacity to 0
    (4, "25%", "25%", ["warning"]), # 1 of 4 pods may be unavailable
    (2, "0%", "0%", ["warning"]),   # both round to 0, so Kubernetes still allows 1 of 2 unavailable
])
def test_max_unavailable_uses_kubernetes_rounding(replicas, surge, unavailable, expected):
    dep, _ = healthy()
    dep["spec"]["replicas"] = replicas
    dep["spec"]["strategy"]["rollingUpdate"] = {"maxSurge": surge, "maxUnavailable": unavailable}
    assert severities(di.analyze(dep, None), "maxUnavailable") == expected
