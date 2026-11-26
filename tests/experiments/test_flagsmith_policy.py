"""Unit tests for the pure preStop policy resolver (no SDK, no network)."""

import pytest

from flagsmith_integration.policy import (
    DEFAULT_DRAIN_SECONDS,
    DEFAULT_SLEEP_SECONDS,
    FALLBACK_MODE,
    MAX_DRAIN_SECONDS,
    MAX_SLEEP_SECONDS,
    FlagReading,
    resolve_mode,
    resolve_seconds,
)

MISSING = FlagReading(found=False)


def test_defaults_match_revision_2_contract():
    assert FALLBACK_MODE == "prestop_sleep"
    assert DEFAULT_SLEEP_SECONDS == 12
    assert DEFAULT_DRAIN_SECONDS == 25
    assert MAX_SLEEP_SECONDS == 15
    assert MAX_DRAIN_SECONDS == 25


@pytest.mark.parametrize(
    "mode", ["none", "prestop_sleep", "sleep_then_drain", "drain_then_exit"]
)
def test_resolve_mode_accepts_every_known_mode(mode):
    assert resolve_mode(FlagReading(found=True, enabled=True, value=mode)) == (mode, None)


@pytest.mark.parametrize(
    ("reading", "reason"),
    [
        (MISSING, "shutdown_mode_missing"),
        (FlagReading(found=True, enabled=False, value="drain_then_exit"), "shutdown_mode_disabled"),
        (FlagReading(found=True, enabled=True, value="Drain_Then_Exit"), "shutdown_mode_unknown_value"),
        (FlagReading(found=True, enabled=True, value=None), "shutdown_mode_unknown_value"),
        (FlagReading(found=True, enabled=True, value=3), "shutdown_mode_unknown_value"),
    ],
)
def test_resolve_mode_falls_back_to_control_with_reason(reading, reason):
    assert resolve_mode(reading) == (FALLBACK_MODE, reason)


@pytest.mark.parametrize(("value", "expected"), [(12, 12.0), (0, 0.0), (7.5, 7.5), ("9", 9.0), (" 4.5 ", 4.5)])
def test_resolve_seconds_accepts_numbers_and_numeric_strings(value, expected):
    reading = FlagReading(found=True, enabled=True, value=value)
    assert resolve_seconds(reading, name="sleep", default=12, maximum=15) == (expected, None)


@pytest.mark.parametrize(
    ("value", "expected", "warning"),
    [(99, 15.0, "sleep_clamped"), (-3, 0.0, "sleep_clamped"), (15.0001, 15.0, "sleep_clamped")],
)
def test_resolve_seconds_clamps_out_of_range_values(value, expected, warning):
    reading = FlagReading(found=True, enabled=True, value=value)
    assert resolve_seconds(reading, name="sleep", default=12, maximum=15) == (expected, warning)


@pytest.mark.parametrize(
    ("reading", "warning"),
    [
        (MISSING, "sleep_missing"),
        (FlagReading(found=True, enabled=False, value=3), "sleep_disabled"),
        (FlagReading(found=True, enabled=True, value="soon"), "sleep_invalid"),
        (FlagReading(found=True, enabled=True, value=True), "sleep_invalid"),
        (FlagReading(found=True, enabled=True, value=None), "sleep_invalid"),
        (FlagReading(found=True, enabled=True, value=float("nan")), "sleep_invalid"),
        (FlagReading(found=True, enabled=True, value="inf"), "sleep_invalid"),
    ],
)
def test_resolve_seconds_uses_default_when_unusable(reading, warning):
    assert resolve_seconds(reading, name="sleep", default=12, maximum=15) == (12.0, warning)
