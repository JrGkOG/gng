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

function StrategyPhaseChips({ mode }: { mode: string }) {
  const guide = mode in MODE_GUIDE ? MODE_GUIDE[mode as ShutdownModeName] : null;
  if (!guide) return null;
  return (
    <div className="ot-phase-chips" aria-label="Shutdown execution sequence">
      <span className={`ot-phase-chip ${guide.usesSleep ? "is-active" : ""}`}>
        {guide.usesSleep ? "preStop Sleep" : "No Sleep"}
      </span>
      <span className="ot-phase-chip">SIGTERM</span>
      <span className={`ot-phase-chip ${guide.usesDrain ? "is-active" : ""}`}>
        {guide.usesDrain ? "Connection Drain" : "Hard Exit"}
      </span>
    </div>
  );
}

function EnvironmentCard({ env }: { env: EnvironmentResult }) {
  const selected = env.decision.selected_mode;
  const reasonText = REASON_LABELS[env.decision.reason] ?? env.decision.reason;
  const verdictTone = env.srm_warning
    ? "fail"
    : selected && selected !== "prestop_sleep"
      ? "ok"
      : "warn";

  return (
    <article className="ot-card" aria-labelledby={`env-${env.environment}`}>
      {/* Winner / Decision Hero Banner */}
      <div className={`ot-verdict-banner tone-${verdictTone}`}>
        <div>
          <p className="ot-section-eyebrow" style={{ marginBlockEnd: "0.25rem" }}>
            ENVIRONMENT: {env.environment} · PROFILE: {env.profile}
          </p>
          <p className="ot-verdict-title" id={`env-${env.environment}`}>
            {selected ? `RECOMMENDED WINNER: ${selected}` : "INCONCLUSIVE — NO WINNER SELECTED"}
          </p>
          <p className="ot-verdict-detail">
            {reasonText} · Decision Label: <strong>{env.decision.label}</strong>
          </p>
        </div>
        <span className={`ot-badge ${env.srm_warning ? "ot-badge-fail" : "ot-badge-ok"}`}>
          {env.srm_warning ? "SRM WARNING" : "TRAFFIC SPLIT OK"}
        </span>
      </div>

      {env.arms.length === 0 ? (
        <div className="ot-alert" role="note">
          <span>
            No scored runs recorded in <code className="ot-code-inline">{env.environment}</code>{" "}
            yet (minimum sample floor: 50 valid runs per arm).
          </span>
        </div>
      ) : (
        <>
          {/* 3-Column Strategy Comparison Cards */}
          <div className="ot-compare-grid">
            {env.arms.map((arm) => {
              const rate = conversionRate(arm);
              const pct = rate !== null ? Math.round(rate * 100) : 0;
              const guide =
                arm.mode in MODE_GUIDE ? MODE_GUIDE[arm.mode as ShutdownModeName] : null;
              const isWinner = selected === arm.mode;
              const tone = isWinner ? "ok" : guide?.tone === "fail" ? "fail" : "";

              return (
                <article key={arm.mode} className={`ot-strategy-card ${tone ? `tone-${tone}` : ""}`}>
                  <div className="ot-mode-option-head">
                    <strong className="mono" style={{ fontSize: "13px" }}>
                      {arm.mode}
                    </strong>
                    <span
                      className={`ot-badge ${isWinner ? "ot-badge-ok" : "ot-badge-cyan"}`}
                    >
                      {isWinner ? "WINNER" : arm.role.toUpperCase()}
                    </span>
                  </div>

                  <div className="ot-kpi-value-row">
                    <span
                      className="ot-kpi-value"
                      style={{
                        fontSize: "26px",
                        color: isWinner ? "var(--emerald)" : "var(--text-primary)",
                      }}
                    >
                      {formatPct(rate)}
                    </span>
                    <span className="ot-kpi-delta">
                      {arm.conversions}/{arm.valid_runs} zero-drop
                    </span>
                  </div>

                  <div
                    className="ot-meter-track"
                    role="img"
                    aria-label={`${pct}% zero-drop runs (${arm.conversions} of ${arm.valid_runs})`}
                  >
                    <div
                      className={`ot-meter-fill ${isWinner ? "" : "tone-cyan"}`}
                      style={{ inlineSize: `${pct}%` }}
                    />
                  </div>

                  <StrategyPhaseChips mode={arm.mode} />

                  <dl className="ot-kv-list" style={{ fontSize: "11.5px" }}>
                    <dt>Win Prob vs Control</dt>
                    <dd>{formatPct(arm.native.win_probability_vs_control)}</dd>
                    <dt>Lift Interval</dt>
                    <dd>{formatLiftInterval(arm.native.lift_interval)}</dd>
                    <dt>Over-60 s Guardrail</dt>
                    <dd>{formatPct(arm.guardrail_over_60s_rate)}</dd>
                    <dt>Excluded Runs</dt>
                    <dd>{excludedTotal(arm)}</dd>
                  </dl>

                  {guide && (
                    <p className="ot-hint" style={{ fontSize: "11.5px" }}>
                      {guide.plainEnglish}
                    </p>
                  )}
                </article>
              );
            })}
          </div>

          {/* Progressive Disclosure: Full 14-Column Statistical & Exclusions Breakdown */}
          <details className="ot-disclosure">
            <summary>
              Full C06 §7 Statistical &amp; 5-Category Exclusion Table ({env.arms.length} arms)
            </summary>
            <div className="ot-disclosure-body">
              <dl className="ot-kv-list">
                <dt>Native Stats Source</dt>
                <dd>{env.provenance.native}</dd>
                <dt>Guardrail Source</dt>
                <dd>{env.provenance.guardrail}</dd>
                <dt>Pairwise Check</dt>
                <dd>
                  {env.pairwise.computed
                    ? `P(A beats B) = ${formatPct(env.pairwise.p_a_beats_b)}`
                    : "Not computed"}{" "}
                  ({env.pairwise.label})
                </dd>
              </dl>

              <div
                className="ot-table-wrapper"
                tabIndex={0}
                role="region"
                aria-label={`${env.environment} arm metrics`}
              >
                <table className="ot-table">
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
                        Excl Total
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
                          <code className="ot-code-inline">{arm.mode}</code>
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
                        <td className="mono" style={colLabel("Lift Interval")}>
                          {formatLiftInterval(arm.native.lift_interval)}
                        </td>
                        <td className="num" style={colLabel("Over 60 s")}>
                          {formatPct(arm.guardrail_over_60s_rate)}
                        </td>
                        <td className="num" style={colLabel("Excl Total")}>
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
    <div className="ot-panel-stack">
      {/* Header + Plain-English Guardrail & Decision Glossary */}
      <section className="ot-card ot-card-surface1" aria-labelledby="results-heading">
        <div className="ot-card-head" style={{ borderBlockEnd: 0, paddingBlockEnd: 0 }}>
          <div>
            <p className="ot-section-eyebrow">STRATEGY BENCHMARKING &amp; GUARDRAIL CRITERIA</p>
            <h2 id="results-heading" className="ot-page-title">
              Experiment Results &amp; Decision Guardrails
            </h2>
            <p className="ot-card-sub">
              Statistical comparison from Flagsmith &amp; the runner ledger with transparent sample
              floor, 60 s guardrail, and exclusion rules
            </p>
          </div>
          {data && (
            <span className={`ot-badge ${data.synthetic ? "ot-badge-warn" : "ot-badge-ok"}`}>
              {data.synthetic ? "SYNTHETIC FIXTURE" : `MEASURED · ${data.protocol_version}`}
            </span>
          )}
        </div>

        <div className="ot-glossary-grid" aria-label="Decision and guardrail criteria">
          <div className="ot-glossary-item">
            <strong>Zero-Drop Conversion</strong>
            <span>A rollout scores as a win ONLY if 100% of offered requests completed HTTP 200.</span>
          </div>
          <div className="ot-glossary-item">
            <strong>Win Confidence (&ge; 95%)</strong>
            <span>Minimum Flagsmith statistical win probability &amp; sample floor (50 runs/arm).</span>
          </div>
          <div className="ot-glossary-item">
            <strong>Over-60 s Speed Guardrail</strong>
            <span>Rollouts exceeding 60 s flag a regression; slow winners are withheld.</span>
          </div>
          <div className="ot-glossary-item">
            <strong>SRM &amp; 5 Exclusions</strong>
            <span>
              Fallback, timing warning, mode mismatch, evidence, and delivery errors are counted
              explicitly — never silently dropped.
            </span>
          </div>
        </div>
      </section>

      {!results && (
        <section className="ot-card">
          <p className="ot-hint">Loading experiment results from GET /api/v1/results...</p>
        </section>
      )}

      {results && !results.ok && (
        <div className="ot-alert tone-fail" role="alert">
          <span>
            <strong>[RESULTS UNAVAILABLE]</strong>{" "}
            <code className="ot-code-inline">GET /api/v1/results</code> returned {results.error}.
            Start the shared API with <code className="ot-code-inline">make api</code>.
          </span>
        </div>
      )}

      {data && (
        <>
          {data.synthetic && (
            <div className="ot-alert" role="note">
              <span>
                <strong>[SYNTHETIC FIXTURE · NOT MEASURED RESULTS]</strong> Loaded from{" "}
                <code className="ot-code-inline">contracts/fixtures/results.synthetic.json</code>{" "}
                while a scored Flagsmith batch is pending.
              </span>
            </div>
          )}

          {data.environments.map((env) => (
            <EnvironmentCard key={env.environment} env={env} />
          ))}

          <details className="ot-disclosure">
            <summary>Raw Experiment Results JSON Terminal ({data.protocol_version})</summary>
            <div className="ot-disclosure-body">
              <div className="ot-action-row">
                <button type="button" className="ot-btn ot-btn-secondary" onClick={handleDownload}>
                  Download Results JSON
                </button>
              </div>
              <pre className="ot-terminal">{JSON.stringify(data, null, 2)}</pre>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
