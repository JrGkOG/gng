# Person C — Deepak

Source: revision 2, page 5. Task wording below is extracted from the source; all work starts unimplemented. Read the PDF for original table formatting.

```text
Person C Flagsmith decisions and export
First handoﬀ: veriﬁed SDK policy ﬁxture today. Done when assignment, analysis, export and native-event checks have
evidence.
Open task and
source
What to build and how to check it
C01 Verify
Flagsmith access
P2,6,7
Check oﬃcial hackathon rules with D, account Experimentation availability, warehouse connection, wizard metric
options and a visible throwaway event now. Do not treat v3’s Day 0 availability statement as proof.
C02 Pin and verify
SDK today
P2,3,6; C3
Pin an exact compatible ﬂagsmith version (v3 proposes ≥6.3.0). Verify local evaluation, 10 s refresh, identity/trait
handling, get_experiment_ﬂag, track_event and event options against that version before coding; deliver adapter
plus ﬁxture to A today.
C03 Flags and
environments
P2,3,7
Create lab-short, lab-long and demo; shutdown_mode with equal thirds and prestop_sleep control; numeric
sleep/drain conﬁguration and rehearsals_enabled. Use workload_proﬁle traits; keep simulated labs separate from
demo svc-<proﬁle> identities.
C04 Exposure
veriﬁcation
P3; C9
On Day 1 prove local evaluation records correct exposures. Test repeated evaluations and multiple pods sharing
one identity; check native unique-identity counting, not just event totals. If unsupported, verify A’s bounded
remote alternative before scoring.
C05 Conversions
and delivery
P3
Conﬁgure exact case-sensitive zero_dropped_requests occurrence metric and veriﬁed event settings. Keep a
durable delivery record/reconciliation path; max_buﬀer_items=1 alone is not a loss-free guarantee. Test
restart/retry behavior and duplicate handling.
C06 Freeze
experiment
protocol
P4; C4, C8, C12,
C14
At Gate 1b (27 Nov, by 12:00), pre-register hypotheses, ﬁxed 12 s sleep across both proﬁles, seeds/distributions,
replica count, client policy, exclusions, analysis rule and the page 2 tie-break. Explain short_api may pay
unnecessary sleep overhead; do not tune anything after observing arm results. REV 2
C07 Sample
counts and
warnings
P4,7
Floor 50 identities/arm/environment (300 total); target 100 (600 total). Verify current native display thresholds,
including conversion requirements. Track sample-ratio warnings and missing outcomes; small or invalid samples
cannot establish a winner.
C08 Decision and
guardrail
P4; C2, C4, C12
Apply the page 2 rule exactly: qualify with ≥95% win probability vs control, lift interval above zero, no SRM warning
and over-60 s rate ≤ control +5 points. If both arms qualify, run the frozen ledger pairwise comparison and
otherwise default to sleep_then_drain; never keep a control that both arms beat. Label guardrail and pairwise
results our own analysis. REV 2
C09 Results and
overrides
P2,4,7; C12
Publish per-arm counts, conversions, win probability, credible interval, ledger guardrail and any pairwise result to
D’s API contract. Apply demo segment overrides for the arm the rule selects; keep control only if no arm qualiﬁes.
Label multiple comparisons exploratory, not family-wide 95% certainty. REV 2
C10 Export recipe
and CI
P5; C1, C2, C16
Generate recipe.yaml with proﬁle/seed, schedule, timings, 50 s grace, replica/update strategy, keep-alive/client
settings, failure predicate, image digest, versions and replay provenance. Export a workﬂow that pins kind, builds
the image from sample_service/, loads it with kind load docker-image and runs B’s replay call. No
Flagsmith key in CI. REV 2
C11 CI outcome
mapping
P5,7
Valid repeated checks: FAIL for ≥2 failures in 3, PASS only for 3 passes; otherwise INCONCLUSIVE, including setup
failures. Implement and verify a neutral GitHub check for inconclusive evidence; ordinary nonzero shell exit is not
automatically neutral.
C12 Bootstrap and
oﬄine SDK
P6; C7
Own scripts/bootstrap_ﬂagsmith.py using the judge’s Management API key, never team keys. Verify the pinned
SDK’s oﬄine environment-ﬁle handler and experiment parity; ship sanitized ﬁxtures. If parity fails, disclose
limitation and use same policy resolver without claiming native oﬄine experiments.
C13 Experiment
fallbacks
P7
If native analysis is unavailable, label ledger comparison as our own and ﬂag loss of native evidence to D. If slow,
use the predeclared ﬂoor; any two-arm short_api redesign needs a separate protocol/run set. Pilot duration
changes require a fresh frozen proﬁle.
C14 Optional
notiﬁcation
P6
Only after core gates: add shutdown_mode webhook to Discord with user-authorized destination and tested
payload. Keep optional integration out of the core critical path.
```
