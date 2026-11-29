from dataclasses import replace

import pytest

from experiments.compare_protocol import allocate_seeds, frozen_profile, plan_runs
from runner.profiles import ClientSettings, TrafficProfile


def test_short_api_values_match_protocol():
    frozen = frozen_profile("c06-v1", TrafficProfile.SHORT_API)

    assert frozen.environment == "lab-short"
    assert (frozen.request_count, frozen.interval_ms) == (80, 250)
    assert frozen.client == ClientSettings(80, 80, 0, 45_000)
    assert frozen.seeds == range(1001, 1301)


def test_long_requests_values_match_protocol():
    frozen = frozen_profile("c06-v1", TrafficProfile.LONG_REQUESTS)

    assert frozen.environment == "lab-long"
    assert (frozen.request_count, frozen.interval_ms) == (20, 1_000)
    assert frozen.client == ClientSettings(20, 20, 0, 45_000)
    assert frozen.seeds == range(2001, 2301)


def test_fallback_allows_short_api_only():
    assert frozen_profile("c06-v1-fallback", TrafficProfile.SHORT_API).environment == "lab-short"
    with pytest.raises(ValueError, match="fallback"):
        frozen_profile("c06-v1-fallback", TrafficProfile.LONG_REQUESTS)


def test_unknown_protocol_refused():
    with pytest.raises(ValueError, match="protocol"):
        frozen_profile("c06-v2", TrafficProfile.SHORT_API)


def test_allocate_takes_next_unused_in_order():
    frozen = frozen_profile("c06-v1", TrafficProfile.SHORT_API)

    assert allocate_seeds(frozen, {1001, 1003}, 3) == (1002, 1004, 1005)


def test_allocate_refuses_when_exhausted():
    frozen = frozen_profile("c06-v1", TrafficProfile.SHORT_API)
    used = set(frozen.seeds) - {1299, 1300}

    with pytest.raises(ValueError, match="seeds"):
        allocate_seeds(frozen, used, 3)


def test_allocate_refuses_non_positive_count():
    frozen = frozen_profile("c06-v1", TrafficProfile.SHORT_API)

    with pytest.raises(ValueError):
        allocate_seeds(frozen, (), 0)


def test_plan_runs_uses_seed_and_window():
    frozen = frozen_profile("c06-v1", TrafficProfile.SHORT_API)

    runs = plan_runs(frozen, (1001, 1002))

    assert [plan.seed for plan, _ in runs] == [1001, 1002]
    for plan, client in runs:
        assert len(plan.requests) == 80
        assert 1_750 <= plan.rollout_offset_ms <= 2_250
        assert client == frozen.client


def test_development_is_an_explicit_binding_for_short_api_fallback():
    profile = TrafficProfile.SHORT_API
    lab = frozen_profile("c06-v1-fallback", profile)
    demo = frozen_profile("c06-v1-fallback", profile, environment="Development")
    assert demo == replace(lab, environment="Development")
    assert frozen_profile("c06-v1", profile, environment="Development").environment == "lab-short"
