import { useMemo, useState } from "react";
import type { CSSProperties } from "react";
import {
  MODE_GUIDE,
  REASON_LABELS,
  aggregateRunsTelemetry,
  conversionRate,
  evaluateSandboxProfile,
  excludedTotal,
  formatLiftInterval,
  formatModeName,
  formatPct,
  formatProfileName,
  summarizeRunsByStrategy,
  triggerSimulateBatch,
  type DevHealth,
  type EnvironmentResult,
  type Fetched,
  type ProfileName,
  type Results,
  type RunRecord,
  type SandboxProfileEvaluation,
  type ShutdownModeName,
} from "../api";
import type { CombinedRunItem } from "./RunsListPanel";

interface ResultsPanelProps {
  runs: CombinedRunItem[];
  results: Fetched<Results> | null;
  devHealth: Fetched<DevHealth> | null;
  onBackToRuns: () => void;
  onInspectRun: (runId: string) => void;
  onSandboxRunCreated: (record: RunRecord) => void;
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
  const reasonText = REASON_LABELS[env.decision.reason] ?? env.decision.reason;
  const heroTone = env.srm_warning
    ? "fail"
    : selected && selected !== "prestop_sleep"
      ? "ok"
      : "warn";

  const totalValid = env.arms.reduce((acc, a) => acc + a.valid_runs, 0);
  const totalExcl = env.arms.reduce((acc, a) => acc + excludedTotal(a), 0);

  return (
    <section style={{ display: "grid", gap: "18px" }} aria-labelledby={`env-${env.environment}`}>
      {/* Decision Hero Banner (Stitch Screen 3) */}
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
              {selected ? `SELECTED: ${formatModeName(selected).toUpperCase()}` : "NO WINNER SELECTED"}
            </span>
            <span className="ot-badge">
              {env.environment} · {formatProfileName(env.profile)}
            </span>
          </div>

          <h2 id={`env-${env.environment}`} className="ot-card-title" style={{ fontSize: "17px" }}>
            {reasonText}
          </h2>
          <p className="ot-hint">
            Decision label: <strong style={{ color: "var(--text-primary)" }}>{env.decision.label}</strong>{" "}
            · Valid scored runs: <span className="mono">{totalValid}</span> · Excluded:{" "}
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
              {env.srm_warning ? "WARNING" : "Balanced"}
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
          {/* 3-Column Strategy Benchmark Matrix (Stitch Screen 3) */}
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
                        {arm.conversions}/{arm.valid_runs} clean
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

          {/* Expandable Statistical Guardrail & 14-Column Breakdown (Stitch Screen 3 Footer Bar) */}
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

function SandboxProfileSection({
  evalData,
  busy,
  bridgeOnline,
  onRunBenchmark,
}: {
  evalData: SandboxProfileEvaluation;
  busy: boolean;
  bridgeOnline: boolean;
  onRunBenchmark: (profile: ProfileName) => void;
}) {
  const heroTone = evalData.winnerMode ? "ok" : "warn";
  const winnerArm = evalData.arms.find((a) => a.mode === evalData.winnerMode) ?? null;

  return (
    <section
      style={{ display: "grid", gap: "16px" }}
      aria-labelledby={`sandbox-eval-${evalData.profile}`}
    >
      <div className={`ot-hero-decision tone-${heroTone}`}>
        <div style={{ display: "grid", gap: "10px" }}>
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px" }}>
            <span className={`ot-badge ${evalData.winnerMode ? "ot-badge-ok" : "ot-badge-warn"}`}>
              <span
                className={`ot-status-pip ${evalData.winnerMode ? "" : "is-warn"}`}
                aria-hidden="true"
              />
              {evalData.winnerMode
                ? `SANDBOX WINNER: ${formatModeName(evalData.winnerMode).toUpperCase()}`
                : "NEED MORE SANDBOX RUNS"}
            </span>
            <span className="ot-badge ot-badge-sky">{evalData.profileLabel}</span>
            <span className="ot-badge">LOCAL SANDBOX · SYNTHETIC</span>
          </div>

          <h2
            id={`sandbox-eval-${evalData.profile}`}
            className="ot-card-title"
            style={{ fontSize: "17px" }}
          >
            {evalData.headline}
          </h2>
          <p className="ot-hint">{evalData.detail}</p>
        </div>

        <div style={{ display: "grid", gap: "10px", justifyItems: "end" }}>
          <div className="ot-hero-boxes" style={{ inlineSize: "100%" }}>
            <div className="ot-hero-mini">
              <span className="ot-label-upper">Evaluated Runs</span>
              <span className="mono" style={{ fontSize: "20px", fontWeight: 600 }}>
                {evalData.totalRuns}
              </span>
              <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                floor: {evalData.minRunsPerArm}+ / arm
              </span>
            </div>

            <div className="ot-hero-mini">
              <span className="ot-label-upper">Winner Survival</span>
              <span
                className="mono"
                style={{
                  fontSize: "20px",
                  fontWeight: 600,
                  color: winnerArm && winnerArm.totalFailed === 0 ? "var(--emerald)" : undefined,
                }}
              >
                {winnerArm ? formatPct(winnerArm.requestSurvivalRate) : "—"}
              </span>
              <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                {winnerArm
                  ? `${winnerArm.zeroDropRuns}/${winnerArm.scorableRuns} zero-drop`
                  : "pending runs"}
              </span>
            </div>
          </div>

          <button
            type="button"
            className={`ot-btn ot-btn-sm ${evalData.winnerMode ? "" : "ot-btn-primary"}`}
            disabled={busy || !bridgeOnline}
            onClick={() => onRunBenchmark(evalData.profile)}
          >
            {busy
              ? `Running 9 ${evalData.profileLabel} runs...`
              : `Run 9-Run Benchmark (${evalData.profileLabel})`}
          </button>
        </div>
      </div>

      <div className="ot-strategy-matrix">
        {evalData.arms.map((arm, idx) => {
          const guide = MODE_GUIDE[arm.mode];
          const isWinner = evalData.winnerMode === arm.mode;
          const clean = arm.scorableRuns > 0 && arm.totalFailed === 0 && arm.totalUnobserved === 0;

          return (
            <article
              key={`${evalData.profile}-${arm.mode}`}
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
                    {guide.label}
                  </h3>
                  <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>{guide.role}</span>
                </div>
                <span
                  className={`ot-badge ${
                    isWinner ? "ot-badge-ok" : arm.totalFailed > 0 ? "ot-badge-fail" : "ot-badge-sky"
                  }`}
                >
                  {isWinner ? "SANDBOX WINNER" : arm.role.toUpperCase()}
                </span>
              </div>

              <div className="ot-strategy-kpis">
                <div className="ot-col-metric">
                  <span className="ot-col-metric-label">Zero-Drop Rate</span>
                  <span
                    className={`ot-kpi-figure ${clean ? "tone-ok" : arm.totalFailed > 0 ? "tone-fail" : ""}`}
                    style={{ fontSize: "20px" }}
                  >
                    {arm.scorableRuns > 0 ? formatPct(arm.zeroDropRate) : "—"}
                  </span>
                  <span className="mono" style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                    {arm.zeroDropRuns}/{arm.scorableRuns} clean runs
                  </span>
                </div>

                <div className="ot-col-metric">
                  <span className="ot-col-metric-label">Request Survival</span>
                  <span
                    className={`ot-kpi-figure ${clean ? "tone-ok" : ""}`}
                    style={{ fontSize: "20px" }}
                  >
                    {arm.totalRequests > 0 ? formatPct(arm.requestSurvivalRate) : "—"}
                  </span>
                  <span className="mono" style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
                    {arm.totalCompleted}/{arm.totalRequests} ok · {arm.totalFailed} dropped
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
                  <span>Observed Drop Profile</span>
                  <span className="mono">{arm.totalFailed} dropped</span>
                </div>
                <LossTrendSvg rate={arm.zeroDropRate} isWinner={isWinner} />
              </div>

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
            </article>
          );
        })}
      </div>
    </section>
  );
}

export default function ResultsPanel({
  runs,
  results,
  devHealth,
  onBackToRuns,
  onInspectRun,
  onSandboxRunCreated,
}: ResultsPanelProps) {
  const data = results?.ok ? results.data : null;
  const bridgeOnline = devHealth?.ok === true;
  const [busyProfile, setBusyProfile] = useState<ProfileName | null>(null);
  const [benchNotice, setBenchNotice] = useState<{
    tone: "ok" | "warn" | "fail" | "info";
    text: string;
  } | null>(null);

  const allAgg = useMemo(() => aggregateRunsTelemetry(runs), [runs]);
  const strategyRows = useMemo(() => summarizeRunsByStrategy(runs), [runs]);
  const longEval = useMemo(() => evaluateSandboxProfile(runs, "long_requests", 2), [runs]);
  const shortEval = useMemo(() => evaluateSandboxProfile(runs, "short_api", 2), [runs]);
  const sandboxCount = useMemo(
    () => runs.filter((r) => r.origin === "dev_sandbox").length,
    [runs],
  );
  const sharedCount = runs.length - sandboxCount;
  const overallZeroDropPct =
    allAgg.zeroDropRate !== null ? Math.round(allAgg.zeroDropRate * 100) : 0;

  const handleRunProfileBenchmark = async (profile: ProfileName) => {
    if (!bridgeOnline) {
      setBenchNotice({
        tone: "warn",
        text: "Sandbox bridge (:8001) is offline. Start it via `make -C simple_web_testing simpleUI`.",
      });
      return;
    }
    setBusyProfile(profile);
    setBenchNotice({
      tone: "info",
      text: `Running 9 live HTTP/1.1 sandbox rollouts (3 per strategy arm) for ${formatProfileName(profile)}...`,
    });
    const seedStart = profile === "short_api" ? 910001 : 900001;
    const res = await triggerSimulateBatch(9, seedStart, profile);
    setBusyProfile(null);
    if (res.ok) {
      res.data.runs.forEach((row) => onSandboxRunCreated(row.record));
      setBenchNotice({
        tone: "ok",
        text: `Completed 9-run ${formatProfileName(profile)} benchmark (${res.data.batch_id}) across all 3 arms — winner updated live.`,
      });
    } else if (res.status === 409) {
      setBenchNotice({
        tone: "warn",
        text: `Blocked by Rehearsals Kill Switch (HTTP 409): ${res.error}`,
      });
    } else {
      setBenchNotice({
        tone: "fail",
        text: `Benchmark failed (${res.status ?? "offline"}): ${res.error}`,
      });
    }
  };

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
      {/* Page Header (Stitch Screen 3) */}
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
            Full cross-strategy metrics, baseline failure totals, Flagsmith assignment benchmarks,
            and 60 s rollout guardrails.
          </p>
        </div>

        <div className="ot-page-actions">
          {data && (
            <>
              <span className={`ot-badge ${data.synthetic ? "ot-badge-warn" : "ot-badge-ok"}`}>
                {data.synthetic ? "SYNTHETIC FIXTURE" : `MEASURED · ${data.protocol_version}`}
              </span>
              <button type="button" className="ot-btn ot-btn-white" onClick={handleDownload}>
                Export JSON
              </button>
            </>
          )}
        </div>
      </div>

      {benchNotice && (
        <div role="status" aria-live="polite" className={`ot-banner tone-${benchNotice.tone}`}>
          <span>{benchNotice.text}</span>
          <button
            type="button"
            className="ot-btn ot-btn-sm"
            onClick={() => setBenchNotice(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Real Measured C06 Campaign Results (shown first when non-synthetic) */}
      {data && !data.synthetic && (
        <>
          {data.environments.map((env) => (
            <EnvironmentSection key={env.environment} env={env} />
          ))}
        </>
      )}

      {/* Live Local Sandbox Profile Evaluations (Real HTTP/1.1 Runs for Long & Short Workloads) */}
      <SandboxProfileSection
        evalData={longEval}
        busy={busyProfile === "long_requests"}
        bridgeOnline={bridgeOnline}
        onRunBenchmark={(p) => void handleRunProfileBenchmark(p)}
      />

      <SandboxProfileSection
        evalData={shortEval}
        busy={busyProfile === "short_api"}
        bridgeOnline={bridgeOnline}
        onRunBenchmark={(p) => void handleRunProfileBenchmark(p)}
      />

      {/* All Loaded Runs — Complete Cross-Strategy & Failure Breakdown */}
      {runs.length > 0 && (
        <section className="ot-card" aria-labelledby="all-strategies-breakdown-heading">
          <div className="ot-card-head">
            <div>
              <h2 id="all-strategies-breakdown-heading" className="ot-card-title">
                All Loaded Runs — Complete Strategy &amp; Failure Breakdown
              </h2>
              <p className="ot-card-sub">
                Combined totals across all {strategyRows.length} tested strategies (including
                intentional failure baselines). Rollout Runs spotlights only the top performer.
              </p>
            </div>
            <span className="ot-badge">
              {sandboxCount} sandbox · {sharedCount} shared :8000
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
                <span>sandbox: {sandboxCount}</span>
                <span>shared :8000: {sharedCount}</span>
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

      {!results && (
        <section className="ot-card">
          <p className="ot-hint">Loading experiment results from GET /api/v1/results...</p>
        </section>
      )}

      {results && !results.ok && (
        <div className="ot-banner tone-fail" role="alert">
          <span>
            <code className="ot-code-inline">GET /api/v1/results</code> returned {results.error}.
            Start the shared API with <code className="ot-code-inline">make api</code>.
          </span>
        </div>
      )}

      {data && data.synthetic && (
        <details className="ot-disclosure">
          <summary>
            Shared API Static Fixture (/api/v1/results · contracts/fixtures/results.synthetic.json —
            Read-Only Sample)
          </summary>
          <div className="ot-disclosure-body">
            <div className="ot-banner tone-warn" role="note">
              <span>
                <strong>Static sample file (not updated by local sandbox runs):</strong>{" "}
                <code className="ot-code-inline">GET /api/v1/results</code> on{" "}
                <code className="ot-code-inline">:8000</code> reads{" "}
                <code className="ot-code-inline">contracts/fixtures/results.synthetic.json</code> by
                default (where <code className="ot-code-inline">lab-short</code> is intentionally
                empty) until a measured <code className="ot-code-inline">doom compare</code> results
                file is passed via <code className="ot-code-inline">DR_DOOM_RESULTS_FILE</code>.
              </span>
            </div>

            {data.environments.map((env) => (
              <EnvironmentSection key={env.environment} env={env} />
            ))}

            <details className="ot-disclosure">
              <summary>Raw Experiment Results JSON ({data.protocol_version})</summary>
              <div className="ot-disclosure-body">
                <pre className="ot-terminal">{JSON.stringify(data, null, 2)}</pre>
              </div>
            </details>
          </div>
        </details>
      )}

      {data && !data.synthetic && (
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
