import type { CSSProperties } from "react";
import {
  MODE_GUIDE,
  REASON_LABELS,
  conversionRate,
  excludedTotal,
  formatLiftInterval,
  formatPct,
  type EnvironmentResult,
  type Fetched,
  type Results,
  type ShutdownModeName,
} from "../api";

interface ResultsPanelProps {
  results: Fetched<Results> | null;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

function EnvironmentCard({ env }: { env: EnvironmentResult }) {
  const selected = env.decision.selected_mode;
  const reasonText = REASON_LABELS[env.decision.reason] ?? env.decision.reason;
  const verdictTone =
    env.srm_warning
      ? "fail"
      : selected && selected !== "prestop_sleep"
        ? "ok"
        : "warn";

  return (
    <article className="nb-card" aria-labelledby={`env-${env.environment}`}>
      <div className={`nb-verdict-banner tone-${verdictTone}`} style={{ boxShadow: "none" }}>
        <div>
          <p className="nb-verdict-title" id={`env-${env.environment}`}>
            {env.environment} ({env.profile}) &rarr;{" "}
            {selected ? `WINNER: ${selected}` : "NO WINNER SELECTED YET"}
          </p>
          <p className="nb-verdict-detail">
            {reasonText} · Label: <strong>{env.decision.label}</strong>
          </p>
        </div>
        <span className={`nb-badge ${env.srm_warning ? "nb-badge-fail" : "nb-badge-ok"}`}>
          {env.srm_warning ? "SRM WARNING" : "TRAFFIC SPLIT OK"}
        </span>
      </div>

      {env.arms.length === 0 ? (
        <div className="nb-alert" role="note">
          <span>
            No scored runs recorded in <code className="nb-code-inline">{env.environment}</code>{" "}
            yet (floor: 50 valid runs per strategy).
          </span>
        </div>
      ) : (
        <>
          {/* Simple Visual Strategy Cards */}
          <div className="nb-compare-grid">
            {env.arms.map((arm) => {
              const rate = conversionRate(arm);
              const pct = rate !== null ? Math.round(rate * 100) : 0;
              const guide =
                arm.mode in MODE_GUIDE ? MODE_GUIDE[arm.mode as ShutdownModeName] : null;
              const isWinner = selected === arm.mode;
              return (
                <article
                  key={arm.mode}
                  className={`nb-compare-card ${isWinner ? "tone-ok" : ""}`}
                >
                  <div className="nb-mode-option-head">
                    <strong>{guide ? guide.label : arm.mode}</strong>
                    <span className={`nb-badge ${isWinner ? "nb-badge-ok" : "nb-badge-info"}`}>
                      {isWinner ? "SELECTED" : arm.role.toUpperCase()}
                    </span>
                  </div>
                  <div
                    className="nb-progress-track"
                    role="img"
                    aria-label={`${pct}% zero-drop runs (${arm.conversions} of ${arm.valid_runs})`}
                  >
                    <div className="nb-progress-fill" style={{ width: `${pct}%` }} />
                  </div>
                  <p className="nb-hint">
                    <strong>
                      {arm.conversions} / {arm.valid_runs}
                    </strong>{" "}
                    zero-drop rollouts ({formatPct(rate)})
                  </p>
                  <p className="nb-hint">
                    Win prob vs control:{" "}
                    <strong>{formatPct(arm.native.win_probability_vs_control)}</strong> · Over 60 s:{" "}
                    <strong>{formatPct(arm.guardrail_over_60s_rate)}</strong> · Excluded:{" "}
                    <strong>{excludedTotal(arm)}</strong>
                  </p>
                </article>
              );
            })}
          </div>

          {/* Progressive Disclosure: Full 14-Column Statistical & Exclusions Breakdown */}
          <details className="nb-disclosure">
            <summary>
              Full Statistical &amp; Exclusion Breakdown ({env.arms.length} arms · 5 exclusion
              categories)
            </summary>
            <div className="nb-disclosure-body">
              <dl className="kv-list">
                <dt>Native Stats Source</dt>
                <dd>{env.provenance.native}</dd>
                <dt>Guardrail Source</dt>
                <dd>{env.provenance.guardrail}</dd>
                <dt>Pairwise Comparison</dt>
                <dd>
                  {env.pairwise.computed
                    ? `P(A beats B) = ${formatPct(env.pairwise.p_a_beats_b)}`
                    : "Not computed"}{" "}
                  ({env.pairwise.label})
                </dd>
              </dl>

              <div
                className="table-wrapper"
                tabIndex={0}
                role="region"
                aria-label={`${env.environment} arm metrics`}
              >
                <table className="nb-table">
                  <thead>
                    <tr>
                      <th scope="col">Strategy</th>
                      <th scope="col">Role</th>
                      <th scope="col" className="num">
                        Valid
                      </th>
                      <th scope="col" className="num">
                        Zero-Drop
                      </th>
                      <th scope="col" className="num">
                        Rate
                      </th>
                      <th scope="col" className="num">
                        Win Prob
                      </th>
                      <th scope="col">Lift Interval</th>
                      <th scope="col" className="num">
                        Over 60 s
                      </th>
                      <th scope="col" className="num">
                        Excl: Total
                      </th>
                      <th scope="col" className="num">
                        Fallback
                      </th>
                      <th scope="col" className="num">
                        Timing
                      </th>
                      <th scope="col" className="num">
                        Mismatch
                      </th>
                      <th scope="col" className="num">
                        Evidence
                      </th>
                      <th scope="col" className="num">
                        Delivery
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {env.arms.map((arm) => (
                      <tr key={arm.mode}>
                        <td style={colLabel("Strategy")}>
                          <code className="nb-code-inline">{arm.mode}</code>
                        </td>
                        <td style={colLabel("Role")}>{arm.role}</td>
                        <td className="num" style={colLabel("Valid")}>
                          {arm.valid_runs}
                        </td>
                        <td className="num" style={colLabel("Zero-Drop")}>
                          {arm.conversions}
                        </td>
                        <td className="num" style={colLabel("Rate")}>
                          {formatPct(conversionRate(arm))}
                        </td>
                        <td className="num" style={colLabel("Win Prob")}>
                          {formatPct(arm.native.win_probability_vs_control)}
                        </td>
                        <td style={colLabel("Lift Interval")}>
                          {formatLiftInterval(arm.native.lift_interval)}
                        </td>
                        <td className="num" style={colLabel("Over 60 s")}>
                          {formatPct(arm.guardrail_over_60s_rate)}
                        </td>
                        <td className="num" style={colLabel("Excl: Total")}>
                          {excludedTotal(arm)}
                        </td>
                        <td className="num" style={colLabel("Fallback")}>
                          {arm.excluded.fallback}
                        </td>
                        <td className="num" style={colLabel("Timing")}>
                          {arm.excluded.timing_warning}
                        </td>
                        <td className="num" style={colLabel("Mismatch")}>
                          {arm.excluded.mode_mismatch}
                        </td>
                        <td className="num" style={colLabel("Evidence")}>
                          {arm.excluded.evidence}
                        </td>
                        <td className="num" style={colLabel("Delivery")}>
                          {arm.excluded.delivery}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </details>
        </>
      )}
    </article>
  );
}

export default function ResultsPanel({ results }: ResultsPanelProps) {
  const data = results?.ok ? results.data : null;

  const handleDownload = () => {
    if (!data) return;
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dr-doom-results-${data.protocol_version}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="nb-panel-inner">
      {/* Plain-English Glossary First */}
      <section className="nb-card" aria-labelledby="glossary-heading">
        <div className="nb-card-head">
          <div>
            <h2 id="glossary-heading" className="nb-card-title">
              How to Read Experiment Results (Plain English)
            </h2>
            <p className="nb-card-sub">
              Every metric from Flagsmith &amp; the runner ledger explained in one sentence
            </p>
          </div>
          {data && (
            <span className={`nb-badge ${data.synthetic ? "nb-badge-warn" : "nb-badge-ok"}`}>
              {data.synthetic ? "SYNTHETIC FIXTURE" : `MEASURED · ${data.protocol_version}`}
            </span>
          )}
        </div>

        <div className="nb-glossary-grid">
          <div className="nb-glossary-item">
            <strong>Zero-Drop Rollout</strong>
            <span>A rollout counts as a win ONLY if 100% of offered requests finished HTTP 200.</span>
          </div>
          <div className="nb-glossary-item">
            <strong>Win Probability (&ge; 95%)</strong>
            <span>Flagsmith&apos;s statistical confidence that a strategy beats the control.</span>
          </div>
          <div className="nb-glossary-item">
            <strong>Over-60 s Rate (Guardrail)</strong>
            <span>Share of rollouts slower than 60 seconds; winning modes cannot regress speed.</span>
          </div>
          <div className="nb-glossary-item">
            <strong>SRM &amp; Exclusions</strong>
            <span>Bad/fallback/mismatched runs are counted transparently — never silently dropped.</span>
          </div>
        </div>
      </section>

      {!results && (
        <div className="nb-card">
          <p className="nb-hint">Loading experiment results from /api/v1/results...</p>
        </div>
      )}

      {results && !results.ok && (
        <div className="nb-alert nb-alert-danger" role="alert">
          <span>
            <strong>[RESULTS UNAVAILABLE]</strong>{" "}
            <code className="nb-code-inline">GET /api/v1/results</code> returned {results.error}.
            Start the shared API with <code className="nb-code-inline">make api</code>.
          </span>
        </div>
      )}

      {data && (
        <>
          {data.synthetic && (
            <div className="nb-alert" role="note">
              <span>
                <strong>[SYNTHETIC FIXTURE · NOT REAL RESULTS]</strong> These numbers come from{" "}
                <code className="nb-code-inline">contracts/fixtures/results.synthetic.json</code>{" "}
                while the live Flagsmith scored batch is pending.
              </span>
            </div>
          )}

          {data.environments.map((env) => (
            <EnvironmentCard key={env.environment} env={env} />
          ))}

          <details className="nb-disclosure">
            <summary>Raw Experiment Results JSON ({data.protocol_version})</summary>
            <div className="nb-disclosure-body">
              <div className="nb-action-row">
                <button type="button" className="nb-btn" onClick={handleDownload}>
                  Download Results JSON
                </button>
              </div>
              <pre className="nb-pre">{JSON.stringify(data, null, 2)}</pre>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
