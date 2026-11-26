# Rehearsal, submission and honest fallback (D11, D12)

## Timeline

| When | What |
|---|---|
| 28 Nov | Full demo dry run on a clean second laptop (`make setup`, `make demo-offline`, `make demo`). Record the completed CI run link. |
| 29 Nov 12:00 | Freeze. Non-result video segments recorded. |
| 29 Nov ~14:00 | Experiments close; C applies the decision rule; record the results segment. |
| 29 Nov ~17:00 | Submit, if the official deadline allows. Check it first. |

## Before submitting

- [ ] Official deadline, rules and required form fields checked on the hackathon page.
- [ ] Video length and hosting limits checked; video uploaded and viewable.
- [ ] Repository visibility matches the rules.
- [ ] Repo and full git history scanned for Flagsmith keys (`git log -p | grep -iE "ser\.|flagsmith.*key"` plus a secret scanner). No `.env` committed.
- [ ] README results match the recorded ledger, not the fixtures.
- [ ] CI run link for the regression recipe included.

## Honest fallback (D12)

If something is not ready, show the evidence that exists and say what is missing.

- **Native Flagsmith results unavailable:** show the ledger counts and label them as our own analysis.
- **Reducer did not finish:** show the original failing recipe and say the reduction is incomplete.
- **CI regression not green:** show the latest run and its failure reason.
- **No winner:** say "The evidence is inconclusive, so we keep the control."
- **Kill switch:** say that no new rollouts start and queued work is canceled. Do not promise that every active disruption stops immediately.
