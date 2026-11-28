from dataclasses import replace
import json

import pytest

from experiments.compare_store import (
    Campaign, append_result, ledger_path, open_campaign, outbox_path, read_campaign,
    read_results, used_seeds, write_batch,
)

CAMPAIGN = Campaign("c06-v1-fallback", "lab-short", "short_api", "dr-doom-sample:local", "sha256:abc")


def test_first_open_writes_campaign_and_resume_with_same_ok(tmp_path):
    assert open_campaign(tmp_path, CAMPAIGN) == CAMPAIGN
    assert open_campaign(tmp_path, CAMPAIGN) == CAMPAIGN
    assert read_campaign(tmp_path) == CAMPAIGN


def test_resume_with_other_environment_refused(tmp_path):
    open_campaign(tmp_path, CAMPAIGN)
    other = Campaign("c06-v1-fallback", "Development", "short_api", "dr-doom-sample:local", "sha256:abc")

    with pytest.raises(ValueError, match="environment"):
        open_campaign(tmp_path, other)


def test_resume_with_other_image_digest_refused(tmp_path):
    open_campaign(tmp_path, CAMPAIGN)
    other = Campaign("c06-v1-fallback", "lab-short", "short_api", "dr-doom-sample:local", "sha256:def")

    with pytest.raises(ValueError, match="image_digest"):
        open_campaign(tmp_path, other)


def test_write_batch_never_overwrites_and_used_seeds_spans_batches(tmp_path):
    first = write_batch(tmp_path, "c06-v1", [("run-a", 1001), ("run-b", 1002)])
    second = write_batch(tmp_path, "c06-v1", [("run-c", 1003)])

    assert (first.name, second.name) == ("0001.json", "0002.json")
    assert json.loads(first.read_text())["runs"][0] == {"run_id": "run-a", "seed": 1001}
    assert used_seeds(tmp_path) == frozenset({1001, 1002, 1003})


def test_used_seeds_empty_for_new_campaign(tmp_path):
    assert used_seeds(tmp_path) == frozenset()


def test_results_round_trip_and_ignore_truncated_last_line(tmp_path):
    append_result(tmp_path, {"run_id": "run-a", "reason": "all_requests_completed"})
    append_result(tmp_path, {"run_id": "run-b", "reason": "mode_mismatch"})
    with (tmp_path / "results.jsonl").open("a") as handle:
        handle.write('{"run_id": "run-c", "rea')

    assert [row["run_id"] for row in read_results(tmp_path)] == ["run-a", "run-b"]


def test_corrupt_middle_line_is_an_error(tmp_path):
    (tmp_path / "results.jsonl").write_text('{"run_id": "a"}\nnot json\n{"run_id": "b"}\n')

    with pytest.raises(ValueError, match="results.jsonl line 2"):
        read_results(tmp_path)


def test_paths_live_in_campaign(tmp_path):
    assert ledger_path(tmp_path) == tmp_path / "ledger.sqlite"
    assert outbox_path(tmp_path) == tmp_path / "conversions.outbox.jsonl"


def test_append_after_truncated_line_keeps_results_readable(tmp_path):
    append_result(tmp_path, {"run_id": "run-a"})
    with (tmp_path / "results.jsonl").open("a") as handle:
        handle.write('{"run_id": "run-b", "rea')

    append_result(tmp_path, {"run_id": "run-c"})

    assert [row["run_id"] for row in read_results(tmp_path)] == ["run-a", "run-c"]


def test_resume_requires_same_experiment(tmp_path):
    original = replace(CAMPAIGN, experiment_id=42)
    open_campaign(tmp_path, original)
    assert open_campaign(tmp_path, original) == original

    with pytest.raises(ValueError, match="experiment_id"):
        open_campaign(tmp_path, replace(original, experiment_id=43))
