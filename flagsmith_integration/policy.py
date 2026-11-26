"""Pure preStop shutdown-policy resolution: flag readings in, validated values out.

No SDK or network here, so the rules are unit-testable and identical for local,
offline and replay evaluation. Defaults follow revision 2: control mode
``prestop_sleep``, sleep 12 s (0-15), drain 25 s (0-25).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

FALLBACK_MODE = "prestop_sleep"
KNOWN_MODES = frozenset({"none", "prestop_sleep", "sleep_then_drain", "drain_then_exit"})

DEFAULT_SLEEP_SECONDS = 12
DEFAULT_DRAIN_SECONDS = 25
MAX_SLEEP_SECONDS = 15
MAX_DRAIN_SECONDS = 25

# Flagsmith feature names (C03). Proposed v1; announce on the board before changing.
SHUTDOWN_MODE_FLAG = "shutdown_mode"
SLEEP_SECONDS_FLAG = "shutdown_sleep_seconds"
DRAIN_SECONDS_FLAG = "shutdown_drain_seconds"
REHEARSALS_FLAG = "rehearsals_enabled"  # environment-level gate checked by B before patching


@dataclass(frozen=True)
class FlagReading:
    """What one evaluated flag looked like, independent of the SDK's classes."""

    found: bool
    enabled: bool = False
    value: object = None


def resolve_mode(reading: FlagReading) -> tuple[str, str | None]:
    """Return ``(mode, fallback_reason)``; reason is None when the flag was used."""
    if not reading.found:
        return FALLBACK_MODE, "shutdown_mode_missing"
    if not reading.enabled:
        return FALLBACK_MODE, "shutdown_mode_disabled"
    if not isinstance(reading.value, str) or reading.value not in KNOWN_MODES:
        return FALLBACK_MODE, "shutdown_mode_unknown_value"
    return reading.value, None


def _as_finite_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def resolve_seconds(
    reading: FlagReading, *, name: str, default: float, maximum: float
) -> tuple[float, str | None]:
    """Return ``(seconds, warning)``: the flag value clamped to ``[0, maximum]``,
    or ``default`` when the flag is missing, disabled or not a finite number."""
    if not reading.found:
        return float(default), f"{name}_missing"
    if not reading.enabled:
        return float(default), f"{name}_disabled"
    number = _as_finite_number(reading.value)
    if number is None:
        return float(default), f"{name}_invalid"
    clamped = min(max(number, 0.0), float(maximum))
    return clamped, (f"{name}_clamped" if clamped != number else None)
