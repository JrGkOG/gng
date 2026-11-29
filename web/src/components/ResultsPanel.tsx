import { useMemo } from "react";
import type { CSSProperties } from "react";
import {
  MODE_GUIDE,
  REASON_TEXT,
  aggregateRunsTelemetry,
  conversionRate,
  excludedTotal,
  formatLiftInterval,
  formatModeName,
  formatPct,
  formatProfileName,
  summarizeRunsByStrategy,
  type EnvironmentResult,
  type Fetched,
  type Results,
  type RunSummary,
  type ShutdownModeName,
} from "../api";

interface ResultsPanelProps {
  runs: RunSummary[];
  results: Fetched<Results> | null;
  onBackToRuns: () => void;
  onInspectRun: (runId: string) => void;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

function LifecycleChips({ mode }: { mode: string }) {
  const guide = mode in MODE_GUIDE ? MODE_GUIDE[mode as ShutdownModeName] : null;
  if (!guide) return null;
  return (
    <div style={{ display: "grid", gap: "6px" }}>
      <span className="ot-label-upper">Execution Lifecycle</span>
      <div className="ot-lifecycle-strip">
        <span className={`ot-phase-chip ${guide.usesSleep ? "is-active" : ""}`}>
          {guide.usesSleep ? "preStop (12s)" : "No preStop"}
        </span>
        <span className="ot-phase-arrow">&rarr;</span>
        <span className="ot-phase-chip">SIGTERM</span>
        <span className="ot-phase-arrow">&rarr;</span>
        <span className={`ot-phase-chip ${guide.usesDrain ? "is-sky" : "is-fail"}`}>
          {guide.usesDrain ? "Drain (25s)" : "exit(0)"}
        </span>
      </div>
    </div>
  );
}

function LossTrendSvg({ rate, isWinner }: { rate: number | null; isWinner: boolean }) {
  const dropRatio = rate === null ? 0 : Math.max(0, 1 - rate);
  const peakY = Math.max(4, Math.round(28 - dropRatio * 24));
  const stroke = isWinner || dropRatio === 0 ? "#4edea3" : dropRatio > 0.15 ? "#fb7185" : "#7bd0ff";
  const points =
    dropRatio === 0
      ? "2,28 180,28"
      : `2,28 62,28 84,${peakY} 110,28 180,28`;

  return (
    <svg
      width="100%"
      height="34"
      viewBox="0 0 182 34"
      preserveAspectRatio="none"
      aria-hidden="true"
      style={{
        background: "var(--bg-canvas)",
        border: "1px solid var(--border-subtle)",
        borderRadius: "4px",
        padding: "2px",
      }}
    >
      <polyline
        fill="none"
        stroke={stroke}
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={points}
      />
    </svg>
  );
}

function EnvironmentSection({ env }: { env: EnvironmentResult }) {
  const selected = env.decision.selected_mode;
  const reasonText = REASON_TEXT[env.decision.reason] ?? env.decision.reason;
  const heroTone = env.srm_warning
    ? "fail"
    : selected && selected !== "prestop_sleep"
      ? "ok"
      : "warn";

  const totalValid = env.arms.reduce((acc, a) => acc + a.valid_runs, 0);
  const totalExcl = env.arms.reduce((acc, a) => acc + excludedTotal(a), 0);

  return (
    <section style={{ display: "grid", gap: "18px" }} aria-labelledby={`env-${env.environment}`}>
      <div className={`ot-hero-decision tone-${heroTone}`}>
        <div style={{ display: "grid", gap: "10px" }}>
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px" }}>
            <span
              className={`ot-badge ${
                heroTone === "ok"
                  ? "ot-badge-ok"
                  : heroTone === "fail"
                    ? "ot-badge-fail"
                    : "ot-badge-warn"
              }`}
            >
              <span
                className={`ot-status-pip ${
                  heroTone === "fail" ? "is-fail" : heroTone === "warn" ? "is-warn" : ""
                }`}
                aria-hidden="true"
              />
              {selected
                ? `SELECTED: ${formatModeName(selected).toUpperCase()}`
                : "NO WINNER SELECTED"}
            </span>
            <span className="ot-badge">
              {env.environment} · {formatProfileName(env.profile)}
            </span>
            {env.decision.unresolved_between_arms && (
              <span className="ot-badge ot-badge-warn">UNRESOLVED BETWEEN ARMS</span>
            )}
          </div>

          <h2 id={`env-${env.environment}`} className="ot-card-title" style={{ fontSize: "17px" }}>
            {reasonText}
          </h2>
          <p className="ot-hint">
            Decision label:{" "}
            <strong style={{ color: "var(--text-primary)" }}>{env.decision.label}</strong> · Valid
            scored runs: <span className="mono">{totalValid}</span> · Excluded:{" "}
            <span className="mono">{totalExcl}</span>
          </p>
        </div>

        <div className="ot-hero-boxes">
          <div className="ot-hero-mini">
            <span className="ot-label-upper">Traffic Split (SRM)</span>
            <span
              className="mono"
              style={{
                fontSize: "20px",
                fontWeight: 600,
                color: env.srm_warning ? "var(--rose)" : "var(--emerald)",
              }}
            >
              {env.srm_warning ? "SRM WARNING" : "Balanced"}
            </span>
            <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
              {env.pairwise.computed
                ? `P(A>B) ${formatPct(env.pairwise.p_a_beats_b)}`
                : env.pairwise.label}
            </span>
          </div>

          <div className="ot-hero-mini">
            <span className="ot-label-upper">Guardrail Threshold</span>
            <span className="mono" style={{ fontSize: "20px", fontWeight: 600 }}>
              60.0s
            </span>
            <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
              floor: 50 valid / arm
            </span>
          </div>
        </div>
      </div>

      {env.arms.length === 0 ? (
        <div className="ot-banner tone-warn" role="note">
          <span>
            No scored runs recorded in <code className="ot-code-inline">{env.environment}</code>{" "}
            yet (minimum sample floor: 50 valid runs per strategy arm).
          </span>
        </div>
      ) : (
        <>
          <div className="ot-strategy-matrix">
            {env.arms.map((arm, idx) => {
              const rate = conversionRate(arm);
              const guide =
                arm.mode in MODE_GUIDE ? MODE_GUIDE[arm.mode as ShutdownModeName] : null;
              const isWinner = selected === arm.mode;

              return (
                <article
                  key={arm.mode}
                  className={`ot-strategy-col ${isWinner ? "is-winner" : ""}`}
                >
                  <div className="ot-card-head">
                    <div>
                      <span className="ot-label-upper">Strategy 0{idx + 1}</span>
                      <h3
                        style={{
                          margin: "4px 0 2px",
                          fontSize: "15px",
                          fontWeight: 600,
                          color: "var(--text-strong)",
                        }}
                      >
                        {formatModeName(arm.mode)}
                      </h3>
                      <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                        {guide ? guide.role : arm.role}
                      </span>
                    </div>
                    <span className={`ot-badge ${isWinner ? "ot-badge-ok" : "ot-badge-sky"}`}>
                      {isWinner ? "RECOMMENDED" : arm.role.toUpperCase()}
                    </span>
                  </div>

                  <div className="ot-strategy-kpis">
                    <div className="ot-col-metric">
                      <span className="ot-col-metric-label">Zero-Drop Rate</span>
                      <span
                        className={`ot-kpi-figure ${isWinner ? "tone-ok" : ""}`}
                        style={{ fontSize: "20px" }}
                      >
                        {formatPct(rate)}
                      </span>
                      <span className="mono" style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                        {arm.conversions}/{arm.valid_runs} valid
                      </span>
                    </div>

                    <div className="ot-col-metric">
                      <span className="ot-col-metric-label">Over 60s Rate</span>
                      <span className="ot-kpi-figure" style={{ fontSize: "20px" }}>
                        {formatPct(arm.guardrail_over_60s_rate)}
                      </span>
                      <span className="mono" style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                        guardrail
                      </span>
                    </div>
                  </div>

                  <LifecycleChips mode={arm.mode} />

                  <div style={{ display: "grid", gap: "6px" }}>
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: "11px",
                        color: "var(--text-muted)",
                      }}
                    >
                      <span>Drop Risk Profile</span>
                      <span className="mono">excluded: {excludedTotal(arm)}</span>
                    </div>
                    <LossTrendSvg rate={rate} isWinner={isWinner} />
                  </div>

                  <dl className="ot-kv-list">
                    <dt>Win Prob vs Control</dt>
                    <dd>{formatPct(arm.native.win_probability_vs_control)}</dd>
                    <dt>Lift Interval</dt>
                    <dd>{formatLiftInterval(arm.native.lift_interval)}</dd>
                  </dl>

                  {guide && (
                    <p
                      className="ot-hint"
                      style={{
                        fontSize: "12px",
                        paddingBlockStart: "10px",
                        borderBlockStart: "1px solid var(--border-subtle)",
                      }}
                    >
                      {guide.plainEnglish}
                    </p>
                  )}
                </article>
              );
            })}
          </div>

          <details className="ot-disclosure">
            <summary>
              Statistical Guardrail &amp; 14-Column C06 §7 Breakdown ({env.arms.length} arms · 5
              exclusion categories)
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
                        Over 60s
                      </th>
                      <th scope="col" className="num">
                        Excl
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
                        <td className="num" style={colLabel("Over 60s")}>
                          {formatPct(arm.guardrail_over_60s_rate)}
                        </td>
                        <td className="num" style={colLabel("Excl")}>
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
    </section>
  );
}

export default function ResultsPanel({
  runs,
  results,
  onBackToRuns,
  onInspectRun,
}: ResultsPanelProps) {
  const data = results?.ok ? results.data : null;
  const allAgg = useMemo(() => aggregateRunsTelemetry(runs), [runs]);
  const strategyRows = useMemo(() => summarizeRunsByStrategy(runs), [runs]);
  const measuredCount = useMemo(() => runs.filter((r) => !r.synthetic).length, [runs]);
  const syntheticCount = runs.length - measuredCount;
  const overallZeroDropPct =
    allAgg.zeroDropRate !== null ? Math.round(allAgg.zeroDropRate * 100) : 0;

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
    <div className="ot-view">
      {/* Page Header */}
      <div className="ot-page-header">
        <div className="ot-page-header-left">
          <nav className="ot-breadcrumbs" aria-label="Breadcrumbs">
            <ol>
              <li>
                <a
                  href="#runs"
                  onClick={(e) => {
                    e.preventDefault();
                    onBackToRuns();
                  }}
                >
                  Dr Doom
                </a>
              </li>
              <li>
                <a href="#results" aria-current="page" onClick={(e) => e.preventDefault()}>
                  Strategy Benchmarks
                </a>
              </li>
            </ol>
          </nav>
          <h1 className="ot-page-title">Strategy Evaluation &amp; Full Breakdown</h1>
          <p className="ot-page-sub">
            C06 Flagsmith experiment verdicts, 60 s rollout guardrails, transparent exclusions, and
            full cross-strategy run totals.
          </p>
        </div>

        <div className="ot-page-actions">
          {data && (
            <>
              <span className={`ot-badge ${data.synthetic ? "ot-badge-warn" : "ot-badge-ok"}`}>
                {data.synthetic
                  ? "SYNTHETIC FIXTURE · NOT A RESULT"
                  : `MEASURED · ${data.protocol_version}`}
              </span>
              <span className="ot-badge">
                {new Date(data.generated_at).toLocaleString()}
              </span>
              <button type="button" className="ot-btn ot-btn-white" onClick={handleDownload}>
                Export JSON
              </button>
            </>
          )}
        </div>
      </div>

      {/* C06 Experiment Results from GET /api/v1/results */}
      {!results && (
        <section className="ot-card">
          <p className="ot-hint">Loading experiment results from GET /api/v1/results...</p>
        </section>
      )}

      {results && !results.ok && (
        <div className="ot-banner tone-fail" role="alert">
          <span>
            <code className="ot-code-inline">GET /api/v1/results</code> returned {results.error}.
            Nothing is shown until real results are served by{" "}
            <code className="ot-code-inline">make api</code>.
          </span>
        </div>
      )}

      {data && (
        <>
          {data.synthetic && (
            <div className="ot-banner tone-warn" role="note">
              <span>
                <strong>Synthetic fixture (not measured results)</strong> — loaded from{" "}
                <code className="ot-code-inline">contracts/fixtures/results.synthetic.json</code>.
                Supply a measured <code className="ot-code-inline">doom compare</code> bundle via{" "}
                <code className="ot-code-inline">DR_DOOM_RESULTS_FILE</code> to display scored
                Flagsmith results.
              </span>
            </div>
          )}

          {data.environments.map((env) => (
            <EnvironmentSection key={env.environment} env={env} />
          ))}
        </>
      )}

      {/* All Loaded Runs — Complete Cross-Strategy & Failure Breakdown */}
      {runs.length > 0 && (
        <section className="ot-card" aria-labelledby="all-strategies-breakdown-heading">
          <div className="ot-card-head">
            <div>
              <h2 id="all-strategies-breakdown-heading" className="ot-card-title">
                All Loaded Runs — Complete Strategy &amp; Failure Breakdown
              </h2>
              <p className="ot-card-sub">
                Combined totals across all {strategyRows.length} tested strategies from{" "}
                <code className="ot-code-inline">GET /api/v1/runs</code> (including intentional
                failure baselines). Rollout Runs spotlights only the top performer.
              </p>
            </div>
            <span className="ot-badge">
              {measuredCount} measured · {syntheticCount} synthetic
            </span>
          </div>

          <div className="ot-kpi-grid-4">
            <article className="ot-kpi-card" style={{ background: "var(--bg-canvas)" }}>
              <div className="ot-kpi-top">
                <span className="ot-label-upper">Total Rehearsals</span>
                <span className="ot-badge">{allAgg.scorableRuns} with traffic</span>
              </div>
              <div className="ot-kpi-figure-row">
                <span className="ot-kpi-figure">{allAgg.totalRuns}</span>
                <span className="ot-kpi-unit">executions</span>
              </div>
              <div className="ot-kpi-foot">
                <span>measured: {measuredCount}</span>
                <span>synthetic: {syntheticCount}</span>
              </div>
            </article>

            <article className="ot-kpi-card" style={{ background: "var(--bg-canvas)" }}>
              <div className="ot-kpi-top">
                <span className="ot-label-upper">Combined Zero-Drop</span>
                <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                  all modes mixed
                </span>
              </div>
              <div className="ot-kpi-figure-row">
                <span className="ot-kpi-figure">
                  {allAgg.zeroDropRate !== null ? formatPct(allAgg.zeroDropRate) : "N/A"}
                </span>
                <span className="ot-kpi-unit">
                  {allAgg.zeroDropRuns}/{allAgg.scorableRuns} clean
                </span>
              </div>
              <div className="ot-progress-line">
                <div className="ot-progress-fill" style={{ inlineSize: `${overallZeroDropPct}%` }} />
              </div>
            </article>

            <article className="ot-kpi-card" style={{ background: "var(--bg-canvas)" }}>
              <div className="ot-kpi-top">
                <span className="ot-label-upper">Combined Survival</span>
                <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                  {allAgg.totalRequests} offered
                </span>
              </div>
              <div className="ot-kpi-figure-row">
                <span className="ot-kpi-figure">
                  {allAgg.requestSurvivalRate !== null
                    ? formatPct(allAgg.requestSurvivalRate)
                    : "N/A"}
                </span>
                <span className="ot-kpi-unit">{allAgg.totalCompleted} ok</span>
              </div>
              <div className="ot-kpi-foot">
                <span>completed: {allAgg.totalCompleted}</span>
                <span>unobserved: {allAgg.totalUnobserved}</span>
              </div>
            </article>

            <article className="ot-kpi-card" style={{ background: "var(--bg-canvas)" }}>
              <div className="ot-kpi-top">
                <span className="ot-label-upper">Total Dropped</span>
                <span
                  className="mono"
                  style={{
                    fontSize: "11px",
                    color: allAgg.worstDropRun ? "var(--rose)" : "var(--emerald)",
                  }}
                >
                  {allAgg.worstDropRun ? `worst: ${allAgg.worstDropRun.requests_failed}` : "0 drops"}
                </span>
              </div>
              <div className="ot-kpi-figure-row">
                <span
                  className={`ot-kpi-figure ${allAgg.totalFailed > 0 ? "tone-fail" : "tone-ok"}`}
                >
                  {allAgg.totalFailed}
                </span>
                <span className="ot-kpi-unit">{allAgg.runsWithDrops} runs w/ drops</span>
              </div>
              <div className="ot-kpi-foot">
                <span>
                  {allAgg.worstDropRun
                    ? formatModeName(allAgg.worstDropRun.assigned_mode)
                    : "all clean"}
                </span>
                {allAgg.worstDropRun && (
                  <button
                    type="button"
                    onClick={() => onInspectRun(allAgg.worstDropRun!.run_id)}
                    style={{
                      background: "transparent",
                      border: 0,
                      padding: 0,
                      color: "var(--sky)",
                      cursor: "pointer",
                      font: "inherit",
                    }}
                  >
                    Trace worst &rarr;
                  </button>
                )}
              </div>
            </article>
          </div>

          <div
            className="ot-table-wrapper"
            tabIndex={0}
            role="region"
            aria-label="Per-strategy loaded run breakdown"
          >
            <table className="ot-table">
              <thead>
                <tr>
                  <th scope="col">Strategy</th>
                  <th scope="col">How It Works</th>
                  <th scope="col" className="num">
                    Runs
                  </th>
                  <th scope="col" className="num">
                    Zero-Drop
                  </th>
                  <th scope="col" className="num">
                    Survival
                  </th>
                  <th scope="col" className="num">
                    Saved
                  </th>
                  <th scope="col" className="num">
                    Dropped
                  </th>
                  <th scope="col" className="num">
                    Unobserved
                  </th>
                </tr>
              </thead>
              <tbody>
                {strategyRows.map((row, idx) => {
                  const guide =
                    row.mode in MODE_GUIDE ? MODE_GUIDE[row.mode as ShutdownModeName] : null;
                  const clean = row.totalFailed === 0 && row.scorableRuns > 0;
                  return (
                    <tr key={row.mode}>
                      <td style={colLabel("Strategy")}>
                        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                          <strong style={{ color: "var(--text-strong)" }}>{row.label}</strong>
                          {idx === 0 && row.scorableRuns > 0 && (
                            <span className="ot-badge ot-badge-ok">BEST</span>
                          )}
                        </div>
                      </td>
                      <td
                        style={{
                          ...colLabel("How It Works"),
                          color: "var(--text-secondary)",
                          maxInlineSize: "340px",
                        }}
                      >
                        {guide ? guide.plainEnglish : "Custom shutdown strategy"}
                      </td>
                      <td className="num" style={colLabel("Runs")}>
                        {row.totalRuns}
                      </td>
                      <td
                        className="num"
                        style={{
                          ...colLabel("Zero-Drop"),
                          color: clean ? "var(--emerald)" : "var(--text-primary)",
                        }}
                      >
                        {row.zeroDropRate !== null ? formatPct(row.zeroDropRate) : "N/A"} (
                        {row.zeroDropRuns}/{row.scorableRuns})
                      </td>
                      <td className="num" style={colLabel("Survival")}>
                        {row.requestSurvivalRate !== null
                          ? formatPct(row.requestSurvivalRate)
                          : "N/A"}
                      </td>
                      <td
                        className="num"
                        style={{ ...colLabel("Saved"), color: "var(--emerald)" }}
                      >
                        {row.totalCompleted}/{row.totalRequests}
                      </td>
                      <td
                        className="num"
                        style={{
                          ...colLabel("Dropped"),
                          color: row.totalFailed > 0 ? "var(--rose)" : "var(--text-secondary)",
                        }}
                      >
                        {row.totalFailed}
                      </td>
                      <td className="num" style={colLabel("Unobserved")}>
                        {row.totalUnobserved}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {data && (
        <details className="ot-disclosure">
          <summary>Raw Experiment Results JSON ({data.protocol_version})</summary>
          <div className="ot-disclosure-body">
            <pre className="ot-terminal">{JSON.stringify(data, null, 2)}</pre>
          </div>
        </details>
      )}
    </div>
  );
}
