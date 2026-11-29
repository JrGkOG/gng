"""Turn `doom compare` campaigns into the section 7 results file that `GET /api/v1/results` serves.

It never picks a winner. Counts, exclusions and guardrail rates come from the campaign evidence;
Flagsmith's native statistics and the decision come from C (C07/C08) as an explicit input file.
Without a decision for an environment it reports `insufficient_sample` with no selected mode.

    python -m api.dr_doom_api.results_export CAMPAIGN_DIR [CAMPAIGN_DIR ...] \
        --out artifacts/results.json [--decisions decisions.json]

decisions.json (written by C after reading the Flagsmith dashboard), one record per Flagsmith
experiment. Each record names the experiment ID it was read from, and it is only applied to the
campaign whose campaign.json has that ID:
    [{"experiment_id": 2451, "environment": "Development",
      "decision": {"selected_mode": "sleep_then_drain", "reason": "one_arm_qualified",
                   "unresolved_between_arms": false, "label": "exploratory"},
      "srm_warning": false,
      "pairwise": {"computed": false, "p_a_beats_b": null, "label": "our own analysis"},
      "native": {"sleep_then_drain": {"win_probability_vs_control": 0.97, "lift_interval": [0.05, 0.31]}}}]

Then serve it with `DR_DOOM_RESULTS_FILE=artifacts/results.json make api`.
"""

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from api.dr_doom_api.models import Results

# Score and delivery reasons from runner/scoring.py and experiments/compare_report.py,
# grouped into the five section 7 exclusion buckets.
EXCLUSION_BUCKETS = {
    "applied_policy_fallback": "fallback",
    "timing_warning": "timing_warning",
    "mode_mismatch": "mode_mismatch",
    "unscored_mode": "mode_mismatch",
    "delivery_missing": "delivery",
    "delivery_pending": "delivery",
    "delivery_rejected": "delivery",
}
EVIDENCE = "evidence"  # every other ineligible reason: missing or conflicting evidence
ROLES = {"prestop_sleep": "control"}
UNDECIDED = {"selected_mode": None, "reason": "insufficient_sample",
             "unresolved_between_arms": False, "label": "exploratory"}


def _bucket(reason: str | None) -> str:
    return EXCLUSION_BUCKETS.get(reason or "", EVIDENCE)


def environment_result(root: Path, decided: dict | None) -> dict:
    # Imported here so the API itself never needs the experiment runtime.
    from experiments.compare_protocol import ARMS
    from experiments.compare_report import build_comparison
    from experiments.compare_report import _with_delivery  # same delivery rule as the report
    from experiments.compare_store import outbox_path, read_campaign, read_results
    from flagsmith_integration.conversion_outbox import Outbox

    campaign = read_campaign(root)
    report = build_comparison(root)
    outbox = Outbox(outbox_path(root)) if outbox_path(root).exists() else None
    rows = [_with_delivery(r, outbox) if r["status"] == "completed" else r for r in read_results(root)]
    decided = decided or {}
    native = decided.get("native", {})

    arms = []
    for mode in ARMS:
        mine = [r for r in rows if r["assigned_mode"] == mode and r["status"] == "completed"]
        excluded = Counter({"fallback": 0, "timing_warning": 0, "mode_mismatch": 0, "evidence": 0, "delivery": 0})
        excluded.update(_bucket(r["reason"]) for r in mine if not r["eligible"])
        summary = report["arms"][mode]
        arms.append({
            "mode": mode,
            "role": ROLES.get(mode, "treatment"),
            "valid_runs": summary["valid"],
            "conversions": summary["conversions"],
            "excluded": dict(excluded),
            "native": native.get(mode, {"win_probability_vs_control": None, "lift_interval": None}),
            "guardrail_over_60s_rate": summary["over_60s_rate"],
        })
    return {
        "environment": campaign.environment,
        "profile": campaign.profile,
        "arms": arms,
        "srm_warning": decided.get("srm_warning", False),
        "pairwise": decided.get("pairwise", {"computed": False, "p_a_beats_b": None, "label": "our own analysis"}),
        "decision": decided.get("decision", UNDECIDED),
        "provenance": {"native": "flagsmith-experimentation", "guardrail": "our own analysis (B ledger)"},
    }


def _decision_for(campaign, records: list[dict]) -> dict | None:
    """The record for this campaign's experiment. A record for the same environment with a missing or
    different experiment ID is refused: the pilot and the scored batch can share an environment."""
    mine = [r for r in records if r.get("environment") == campaign.environment]
    for record in mine:
        if type(record.get("experiment_id")) is not int:
            raise ValueError(f"a decision for {campaign.environment!r} has no experiment_id")
    if mine and campaign.experiment_id is None:
        raise ValueError(f"the {campaign.environment!r} campaign records no experiment_id, so no decision can be bound to it")
    matching = [r for r in mine if r["experiment_id"] == campaign.experiment_id]
    if len(matching) > 1:
        raise ValueError(f"more than one decision for experiment {campaign.experiment_id}")
    return matching[0] if matching else None


def build_results(roots: list[Path], decisions: list[dict], *, empty: dict[str, str] | None = None) -> dict:
    """Validate against the API model, so a file the API would reject is never written."""
    from experiments.compare_store import read_campaign

    if not isinstance(decisions, list):
        raise ValueError("decisions must be a list of records, each with an experiment_id")
    campaigns = [read_campaign(root) for root in roots]
    names = [c.environment for c in campaigns] + list(empty or {})
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ValueError(
            f"environment {', '.join(map(repr, duplicates))} appears more than once; the results page shows "
            "one row per environment, so export the scored campaign by itself (leave the pilot out)"
        )
    protocols = {c.protocol for c in campaigns}
    if len(protocols) != 1:
        raise ValueError(f"campaigns use different protocols: {sorted(protocols)}")
    used = set()
    environments = []
    for root, campaign in zip(roots, campaigns):
        record = _decision_for(campaign, decisions)
        if record is not None:
            used.add(id(record))
        environments.append(environment_result(root, record))
    unused = [r.get("experiment_id") for r in decisions if id(r) not in used]
    if unused:
        raise ValueError(f"decisions for experiments {unused} match no campaign's experiment_id")
    # PROTOCOL.md section 7: an environment with no scored runs is listed with arms: [], never left out.
    for name, profile in (empty or {}).items():
        environments.append({
            "environment": name, "profile": profile, "arms": [], "srm_warning": False,
            "pairwise": {"computed": False, "p_a_beats_b": None, "label": "our own analysis"},
            "decision": UNDECIDED,
            "provenance": {"native": "flagsmith-experimentation", "guardrail": "our own analysis (B ledger)"},
        })
    payload = {
        "protocol_version": protocols.pop(),
        "synthetic": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environments": environments,
    }
    return Results.model_validate(payload).model_dump(mode="json")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="results_export", description=__doc__.splitlines()[0])
    parser.add_argument("campaigns", nargs="+", type=Path, help="doom compare campaign directories")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--decisions", type=Path, help="C's decisions and native statistics per environment")
    parser.add_argument("--empty", action="append", default=[], metavar="ENV=PROFILE",
                        help="list an environment with no scored runs, e.g. lab-long=long_requests")
    args = parser.parse_args(argv)
    try:
        decisions = json.loads(args.decisions.read_text()) if args.decisions else []
        empty = dict(item.split("=", 1) for item in args.empty)
        results = build_results(args.campaigns, decisions, empty=empty)
    except (OSError, ValueError) as error:
        print(f"results_export: {error}", file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + "\n")
    print(f"wrote {args.out} ({len(results['environments'])} environment(s), protocol {results['protocol_version']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
