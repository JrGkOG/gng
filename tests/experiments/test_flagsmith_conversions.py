"""C05 publisher: B's `publish(identity, event)` hook with durable, confirmed delivery."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from flagsmith_fake_api import EVENTS_PATH, FakeFlagsmith

from flagsmith_integration.conversion_outbox import Outbox
from flagsmith_integration.conversion_sender import EventSender
from flagsmith_integration.conversions import ConversionPublisher

TEST_KEY = "ser.test-only-not-a-real-key"
EVENT = "zero_dropped_requests"
TRAITS = {"workload_profile": "short_api", "traffic": "simulated"}


@pytest.fixture
def fake():
    server = FakeFlagsmith(document={}).start()
    yield server
    server.stop()


def identity(name: str = "sim-short_api-r1", traits: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(identifier=name, traits=TRAITS if traits is None else traits)


def publisher(fake: FakeFlagsmith, path, **kwargs) -> ConversionPublisher:
    sender = EventSender(TEST_KEY, events_api_url=fake.base_url, timeout_seconds=1.0)
    return ConversionPublisher(Outbox(path), sender, backoff_seconds=(0, 0), **kwargs)


def posts(fake: FakeFlagsmith) -> list[dict]:
    return [r.body["events"][0] for r in fake.requests if r.method == "POST" and r.path == EVENTS_PATH]


def queued_lines(path) -> list[dict]:
    return [rec for rec in map(json.loads, path.read_text().splitlines()) if rec["kind"] == "queued"]


def run(coro):
    return asyncio.run(coro)


def test_publish_delivers_and_records(fake, tmp_path):
    path = tmp_path / "outbox.jsonl"
    disposition = run(publisher(fake, path)(identity(), EVENT))

    assert (disposition.status, disposition.attempts, disposition.last_error) == ("delivered", 1, None)
    assert Outbox(path).get(disposition.event_id).status == "delivered"
    assert posts(fake)[0]["identifier"] == "sim-short_api-r1" and posts(fake)[0]["event"] == EVENT


def test_republish_delivered_is_suppressed(fake, tmp_path):
    pub = publisher(fake, tmp_path / "outbox.jsonl")
    run(pub(identity(), EVENT))
    again = run(pub(identity(), EVENT))

    assert again.status == "duplicate_suppressed"
    assert len(posts(fake)) == 1


def test_transient_then_success_retries_within_call(fake, tmp_path):
    fake.events_responses.append((503, {}))
    disposition = run(publisher(fake, tmp_path / "outbox.jsonl")(identity(), EVENT))
    assert (disposition.status, disposition.attempts) == ("delivered", 2)


def test_exhausted_attempts_stay_pending_then_retry_pending_delivers(fake, tmp_path):
    fake.events_responses.extend([(503, {})] * 3)
    pub = publisher(fake, tmp_path / "outbox.jsonl")
    first = run(pub(identity(), EVENT))
    assert (first.status, first.attempts, first.last_error) == ("pending", 3, "http_503")

    [retried] = run(pub.retry_pending())
    assert (retried.status, retried.attempts) == ("delivered", 4)


def test_restart_recovers_pending(fake, tmp_path):
    path = tmp_path / "outbox.jsonl"
    fake.events_responses.extend([(503, {})] * 3)
    run(publisher(fake, path)(identity(), EVENT))

    [recovered] = run(publisher(fake, path).retry_pending())  # a fresh process

    assert recovered.status == "delivered"
    sent = posts(fake)
    assert sent[0]["timestamp"] == sent[-1]["timestamp"]
    assert sent[0]["metadata"]["event_id"] == sent[-1]["metadata"]["event_id"]


def test_rejected_is_final_and_not_retried(fake, tmp_path):
    fake.events_responses.append((202, {"accepted": 0, "rejected": [{"index": 0, "reason": "bad"}]}))
    pub = publisher(fake, tmp_path / "outbox.jsonl")
    assert run(pub(identity(), EVENT)).status == "rejected"

    assert run(pub.retry_pending()) == ()
    assert len(posts(fake)) == 1


def test_concurrent_same_identity_single_send(fake, tmp_path):
    path = tmp_path / "outbox.jsonl"
    pub = publisher(fake, path)

    async def both():
        return await asyncio.gather(pub(identity(), EVENT), pub(identity(), EVENT))

    first, second = run(both())
    assert {first.status, second.status} == {"delivered", "duplicate_suppressed"}
    assert len(queued_lines(path)) == 1
    assert len(posts(fake)) == 1


def test_unserialisable_traits_rejected_locally(fake, tmp_path):
    disposition = run(publisher(fake, tmp_path / "outbox.jsonl")(identity(traits={"x": object()}), EVENT))
    assert (disposition.status, disposition.last_error) == ("rejected", "invalid_traits")
    assert posts(fake) == []


def test_reconcile_counts(fake, tmp_path):
    pub = publisher(fake, tmp_path / "outbox.jsonl")
    delivered = run(pub(identity("sim-a"), EVENT))
    fake.events_responses.extend([(503, {})] * 3)
    pending = run(pub(identity("sim-b"), EVENT))
    fake.events_responses.append((400, {}))
    rejected = run(pub(identity("sim-c"), EVENT))

    report = pub.reconcile()

    assert (report["delivered"], report["pending"], report["rejected"]) == (1, 1, 1)
    assert report["pending_ids"] == [pending.event_id]
    assert report["rejected_ids"] == [rejected.event_id]
    assert delivered.event_id not in report["pending_ids"] + report["rejected_ids"]


def test_disposition_is_logged_without_key(fake, tmp_path, caplog):
    with caplog.at_level("INFO", logger="flagsmith_integration.conversions"):
        disposition = run(publisher(fake, tmp_path / "outbox.jsonl")(identity(), EVENT))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("conversion_disposition ")]
    assert json.loads(lines[0].removeprefix("conversion_disposition ")) == disposition.to_dict()
    assert TEST_KEY not in caplog.text


def test_works_as_runner_hook(fake, tmp_path):
    scoring = pytest.importorskip("runner.scoring", reason="runner deps (httpx) not installed")
    from runner.identity import lab_identity
    from runner.profiles import TrafficProfile

    pub = publisher(fake, tmp_path / "outbox.jsonl")
    lab = lab_identity(TrafficProfile.SHORT_API, "r7")
    score = scoring.Score(True, True, "all_requests_completed")

    assert run(scoring.deliver_conversion(lab, score, pub)) is True
    [sent] = posts(fake)
    assert (sent["identifier"], sent["event"]) == ("sim-short_api-r7", scoring.CONVERSION)
    assert sent["traits"] == {"workload_profile": "short_api", "traffic": "simulated"}


def test_from_env_requires_key(tmp_path):
    with pytest.raises(ValueError, match="FLAGSMITH_ENVIRONMENT_KEY"):
        ConversionPublisher.from_env({}, outbox_path=tmp_path / "outbox.jsonl")


def test_from_env_builds_working_publisher(fake, tmp_path):
    pub = ConversionPublisher.from_env(
        {"FLAGSMITH_ENVIRONMENT_KEY": TEST_KEY, "FLAGSMITH_EVENTS_API_URL": fake.base_url},
        outbox_path=tmp_path / "outbox.jsonl",
    )
    assert run(pub(identity(), EVENT)).status == "delivered"


def cli_env(fake: FakeFlagsmith) -> dict:
    return {"FLAGSMITH_ENVIRONMENT_KEY": TEST_KEY, "FLAGSMITH_EVENTS_API_URL": fake.base_url}


def test_cli_reconcile_reports_and_exit_code(fake, tmp_path, capsys, monkeypatch):
    from flagsmith_integration.conversions import main

    path = tmp_path / "outbox.jsonl"
    fake.events_responses.extend([(503, {})] * 3)
    run(publisher(fake, path)(identity(), EVENT))
    for key, value in cli_env(fake).items():
        monkeypatch.setenv(key, value)

    assert main(["reconcile", "--outbox", str(path)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert (report["pending"], report["delivered"]) == (1, 0)

    assert main(["retry", "--outbox", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["pending"] == 0
    assert main(["reconcile", "--outbox", str(path)]) == 0


def test_cli_output_never_contains_key(fake, tmp_path, capsys, monkeypatch):
    from flagsmith_integration.conversions import main

    path = tmp_path / "outbox.jsonl"
    run(publisher(fake, path)(identity(), EVENT))
    for key, value in cli_env(fake).items():
        monkeypatch.setenv(key, value)
    main(["reconcile", "--outbox", str(path)])
    main(["retry", "--outbox", str(path)])
    captured = capsys.readouterr()
    assert TEST_KEY not in captured.out + captured.err


def test_cli_reconcile_works_without_key(fake, tmp_path, capsys, monkeypatch):
    from flagsmith_integration.conversions import main

    path = tmp_path / "outbox.jsonl"
    run(publisher(fake, path)(identity(), EVENT))
    monkeypatch.delenv("FLAGSMITH_ENVIRONMENT_KEY", raising=False)
    assert main(["reconcile", "--outbox", str(path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["delivered"], report["pending"]) == (1, 0)
    assert report["outbox"] == str(path.resolve())


def test_cli_reconcile_fails_loudly_on_missing_outbox(tmp_path, capsys):
    # Review I2: a typo or wrong working directory must not read as "0 pending".
    from flagsmith_integration.conversions import main

    missing = tmp_path / "typo.jsonl"
    assert main(["reconcile", "--outbox", str(missing)]) == 2
    assert str(missing.resolve()) in capsys.readouterr().err


def test_lane_deadline_never_loses_a_queued_conversion(fake, tmp_path):
    # Review C1: B wraps publish in asyncio.timeout per lane; a lane cancelled while another
    # identity is sending must still leave a durable pending record for retry.
    path = tmp_path / "outbox.jsonl"
    fake.events_delay_seconds = 0.5
    pub = publisher(fake, path)

    async def lane(name: str):
        try:
            async with asyncio.timeout(0.3):
                return await pub(identity(name), EVENT)
        except TimeoutError:
            return None

    async def both():
        return await asyncio.gather(lane("sim-a"), lane("sim-b"))

    run(both())
    entries = {e.identifier: e.status for e in Outbox(path).entries()}
    assert entries == {"sim-a": "pending", "sim-b": "pending"}


def test_retry_pending_continues_past_a_failing_entry(fake, tmp_path, monkeypatch):
    # Review I1: one entry whose send raises must not stop the rest from being retried.
    path = tmp_path / "outbox.jsonl"
    fake.events_responses.extend([(503, {})] * 6)
    pub = publisher(fake, path)
    first = run(pub(identity("sim-a"), EVENT))
    run(pub(identity("sim-b"), EVENT))
    real_send = pub._sender.send

    def flaky(entry):
        if entry.event_id == first.event_id:
            raise RuntimeError("boom")
        return real_send(entry)

    monkeypatch.setattr(pub._sender, "send", flaky)
    results = {d.event_id: d.status for d in run(pub.retry_pending())}
    assert results[first.event_id] == "pending"
    assert sorted(results.values()) == ["delivered", "pending"]
