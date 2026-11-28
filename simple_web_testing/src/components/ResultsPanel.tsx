import { useState } from "react";
import type { CSSProperties } from "react";
import {
  conversionRate,
  excludedTotal,
  formatLiftInterval,
  formatPct,
  REASON_LABELS,
  type Fetched,
  type Results,
} from "../api";

interface ResultsPanelProps {
  results: Fetched<Results> | null;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

export default function ResultsPanel({ results }: ResultsPanelProps) {
  const [showRawJson, setShowRawJson] = useState(false);

  if (results === null) {
    return (
      <div className="nb-panel-inner">
        <article className="nb-card">
          <p className="mono">Loading experiment results from GET /api/v1/results...</p>
        </article>
      </div>
    );
  }

  if (!results.ok) {
    return (
      <div className="nb-panel-inner">
        <div className="nb-alert nb-alert--error" role="alert">
          <span>
            <strong>[RESULTS UNAVAILABLE]</strong> GET /api/v1/results returned{" "}
            <span className="mono">{results.error}</span>
            {results.status ? ` (HTTP ${results.status})` : ""}. Invalid or missing evidence is
            never substituted with fake values.
          </span>
        </div>
      </div>
    );
  }

  const data = results.data;
  const downloadHref = `data:application/json;charset=utf-8,${encodeURIComponent(
    JSON.stringify(data, null, 2),
  )}`;

  return (
    <div className="nb-panel-inner">
      {data.synthetic && (
        <div className="nb-alert" role="note">
          <span>
            <strong>[SYNTHETIC FIXTURE — NOT A MEASURED RESULT]</strong>{" "}
            <code className="nb-code-inline">GET /api/v1/results</code> is currently serving{" "}
            <code className="nb-code-inline">synthetic: true</code> fixture data. Do not cite these
            numbers as live Flagsmith experiment outcomes.
          </span>
        </div>
      )}

      {/* Protocol Metadata Bar */}
      <article className="nb-card">
        <header>
          <h2>C06 Experiment Results & Decisions</h2>
          <div className="filter-bar">
            <span className="nb-badge nb-badge--info">protocol={data.protocol_version}</span>
            <span className={`nb-badge ${data.synthetic ? "nb-badge--warn" : "nb-badge--ok"}`}>
              {data.synthetic ? "SYNTHETIC FIXTURE" : "MEASURED EVIDENCE"}
            </span>
            <a className="nb-btn nb-btn--primary" href={downloadHref} download="dr-doom-results.json">
              Download results.json
            </a>
          </div>
        </header>

        <dl className="spec-grid">
          <div className="spec-item">
            <dt>Protocol Version</dt>
            <dd>{data.protocol_version}</dd>
          </div>
          <div className="spec-item">
            <dt>Generated At</dt>
            <dd>{new Date(data.generated_at).toLocaleString()}</dd>
          </div>
          <div className="spec-item">
            <dt>Environments</dt>
            <dd>{data.environments.length}</dd>
          </div>
          <div className="spec-item">
            <dt>Data Classification</dt>
            <dd>{data.synthetic ? "Synthetic Fixture" : "Live Scored Lab"}</dd>
          </div>
        </dl>
      </article>

      {/* One Complete Card Per Environment */}
      {data.environments.map((env) => {
        const picked = env.decision.selected_mode;
        const totalValid = env.arms.reduce((acc, a) => acc + a.valid_runs, 0);
        const totalExcluded = env.arms.reduce((acc, a) => acc + excludedTotal(a), 0);

        return (
          <article key={env.environment} className="nb-card">
            <header>
              <div>
                <h3>
                  Environment: <span className="mono">{env.environment}</span> ({env.profile})
                </h3>
              </div>
              <div className="filter-bar">
                <span className={`nb-badge ${picked ? "nb-badge--ok" : "nb-badge--warn"}`}>
                  {picked ? `[SELECTED] ${picked}` : "[NO PICK] None Selected"}
                </span>
                <span className={`nb-badge ${env.srm_warning ? "nb-badge--fail" : "nb-badge--ok"}`}>
                  {env.srm_warning ? "[SRM WARNING]" : "[SRM OK]"}
                </span>
                <span className="nb-badge nb-badge--lilac">{env.decision.label}</span>
              </div>
            </header>

            {/* Decision, Pairwise & Provenance Spec Grid */}
            <dl className="spec-grid" style={{ marginBottom: "1rem" }}>
              <div className="spec-item" style={{ background: picked ? "var(--green)" : "var(--yellow)" }}>
                <dt>Selected Mode</dt>
                <dd>{picked ?? "null (no pick)"}</dd>
              </div>
              <div className="spec-item">
                <dt>Decision Reason</dt>
                <dd>{env.decision.reason}</dd>
              </div>
              <div className="spec-item">
                <dt>Plain Explanation</dt>
                <dd style={{ fontFamily: "var(--font-sans)", fontWeight: 500 }}>
                  {REASON_LABELS[env.decision.reason] ?? env.decision.reason}
                </dd>
              </div>
              <div className="spec-item">
                <dt>Unresolved Between Arms</dt>
                <dd>{env.decision.unresolved_between_arms ? "YES (default stands)" : "NO"}</dd>
              </div>
              <div className="spec-item">
                <dt>Pairwise Analysis ({env.pairwise.label})</dt>
                <dd>
                  {env.pairwise.computed
                    ? `P(A beats B) = ${formatPct(env.pairwise.p_a_beats_b)}`
                    : "not computed"}
                </dd>
              </div>
              <div className="spec-item">
                <dt>Valid / Excluded Runs</dt>
                <dd>
                  {totalValid} valid / {totalExcluded} excluded
                </dd>
              </div>
              <div className="spec-item">
                <dt>Native Provenance</dt>
                <dd>{env.provenance.native}</dd>
              </div>
              <div className="spec-item">
                <dt>Guardrail Provenance</dt>
                <dd>{env.provenance.guardrail}</dd>
              </div>
            </dl>

            {env.arms.length === 0 ? (
              <div className="nb-alert nb-alert--info" role="note">
                <span>
                  <strong>[EMPTY ENVIRONMENT]</strong> No scored arms have been recorded for{" "}
                  <code className="nb-code-inline">{env.environment}</code> yet (
                  <code className="nb-code-inline">arms: []</code>,{" "}
                  <code className="nb-code-inline">{env.decision.reason}</code>).
                </span>
              </div>
            ) : (
              <>
                {/* Visual Zero-Drop Rate Bars */}
                <div className="bar-list" style={{ marginBottom: "1.1rem" }}>
                  {env.arms.map((arm) => {
                    const rate = conversionRate(arm);
                    const pctWidth = rate !== null ? Math.round(rate * 100) : 0;
                    const fillClass =
                      arm.role === "control"
                        ? "bar-fill--control"
                        : rate !== null && rate < 0.6
                          ? "bar-fill--fail"
                          : "";
                    return (
                      <div key={arm.mode} className="bar-row">
                        <div className="bar-row-head">
                          <span>
                            {arm.mode} ({arm.role})
                            {picked === arm.mode ? " [SELECTED]" : ""}
                          </span>
                          <span>
                            {arm.conversions}/{arm.valid_runs} zero-drop ({formatPct(rate)}) ·{" "}
                            {excludedTotal(arm)} excluded
                          </span>
                        </div>
                        <div className="bar-track" aria-hidden="true">
                          <div
                            className={`bar-fill ${fillClass}`}
                            style={{ width: `${pctWidth}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Full Per-Arm Statistics & 5-Column Exclusions Table */}
                <div
                  tabIndex={0}
                  role="region"
                  aria-labelledby={`arms-caption-${env.environment}`}
                  className="table-wrapper"
                >
                  <table className="nb-table">
                    <caption id={`arms-caption-${env.environment}`}>
                      {env.environment} ({env.profile}) — per-arm zero-drop conversions, native
                      Flagsmith statistics, guardrail &gt;60 s rate, and full 5-category exclusions
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Mode</th>
                        <th scope="col">Role</th>
                        <th scope="col">Valid Runs</th>
                        <th scope="col">Zero-Drop</th>
                        <th scope="col">Zero-Drop %</th>
                        <th scope="col">Win Prob vs Control</th>
                        <th scope="col">Lift Interval</th>
                        <th scope="col">Over-60s Rate</th>
                        <th scope="col">Excl: Fallback</th>
                        <th scope="col">Excl: Timing</th>
                        <th scope="col">Excl: Mismatch</th>
                        <th scope="col">Excl: Evidence</th>
                        <th scope="col">Excl: Delivery</th>
                        <th scope="col">Excl: Total</th>
                      </tr>
                    </thead>
                    <tbody>
                      {env.arms.map((arm) => (
                        <tr key={arm.mode}>
                          <th scope="row">{arm.mode}</th>
                          <td className="mono" style={colLabel("Role")}>
                            {arm.role}
                          </td>
                          <td className="mono num" style={colLabel("Valid Runs")}>
                            {arm.valid_runs}
                          </td>
                          <td className="mono num" style={colLabel("Zero-Drop")}>
                            {arm.conversions}
                          </td>
                          <td className="mono num" style={colLabel("Zero-Drop %")}>
                            {formatPct(conversionRate(arm))}
                          </td>
                          <td className="mono num" style={colLabel("Win Prob vs Control")}>
                            {formatPct(arm.native.win_probability_vs_control)}
                          </td>
                          <td className="mono num" style={colLabel("Lift Interval")}>
                            {formatLiftInterval(arm.native.lift_interval)}
                          </td>
                          <td className="mono num" style={colLabel("Over-60s Rate")}>
                            {formatPct(arm.guardrail_over_60s_rate)}
                          </td>
                          <td className="mono num" style={colLabel("Excl: Fallback")}>
                            {arm.excluded.fallback}
                          </td>
                          <td className="mono num" style={colLabel("Excl: Timing")}>
                            {arm.excluded.timing_warning}
                          </td>
                          <td className="mono num" style={colLabel("Excl: Mismatch")}>
                            {arm.excluded.mode_mismatch}
                          </td>
                          <td className="mono num" style={colLabel("Excl: Evidence")}>
                            {arm.excluded.evidence}
                          </td>
                          <td className="mono num" style={colLabel("Excl: Delivery")}>
                            {arm.excluded.delivery}
                          </td>
                          <td className="mono num" style={colLabel("Excl: Total")}>
                            <strong>{excludedTotal(arm)}</strong>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </article>
        );
      })}

      {/* Raw Results JSON Toggle */}
      <article className="nb-card nb-card--muted">
        <header>
          <h3>Developer Raw Results JSON</h3>
          <button
            type="button"
            className="nb-btn"
            aria-expanded={showRawJson}
            onClick={() => setShowRawJson((v) => !v)}
          >
            {showRawJson ? "Hide Raw JSON" : "Show Raw JSON"}
          </button>
        </header>
        {showRawJson && <pre className="nb-pre">{JSON.stringify(data, null, 2)}</pre>}
      </article>
    </div>
  );
}
