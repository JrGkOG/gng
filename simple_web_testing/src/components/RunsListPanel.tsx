import { useMemo, useState } from "react";
import {
  aggregateRunsTelemetry,
  formatPct,
  type ManualFlagState,
  type RunSummary,
  type ShutdownModeName,
} from "../api";

export interface CombinedRunItem extends RunSummary {
  origin: "shared_api" | "dev_sandbox";
}

interface RunsListPanelProps {
  runs: CombinedRunItem[];
  selectedRunId: string | null;
  flags: ManualFlagState;
  quickBusy: "single" | "compare" | null;
  onInspectRun: (runId: string) => void;
  onOpenSwitches: () => void;
  onTriggerSingle: () => void;
  onTriggerCompare: () => void;
}

type StrategyFilter = "all" | ShutdownModeName;
type SourceFilter = "all" | "dev_sandbox" | "measured" | "synthetic";
type SortOrder = "loaded" | "drops" | "volume";

const STRATEGY_FILTERS: StrategyFilter[] = [
  "all",
  "none",
  "prestop_sleep",
  "sleep_then_drain",
  "drain_then_exit",
];

function ShutdownCurve({
  completed,
  failed,
  total,
}: {
  completed: number;
  failed: number;
  total: number;
}) {
  const ratio = total > 0 ? completed / total : 1;
  const hasDrops = failed > 0;
  const dipY = Math.min(24, Math.max(8, Math.round(6 + (1 - ratio) * 20)));
  const stroke = hasDrops ? "#fb7185" : "#4edea3";
  const path = hasDrops
    ? `M2,7 C28,7 48,10 66,${dipY} C82,${dipY} 96,13 122,12`
    : "M2,8 C32,8 56,12 78,18 C96,22 108,22 122,22";

  return (
    <div className="ot-curve-wrap" aria-hidden="true">
      <span className="ot-col-metric-label" style={{ fontSize: "9.5px" }}>
        {hasDrops ? "shutdown drop curve" : "clean drain curve"}
      </span>
      <svg width="124" height="28" viewBox="0 0 124 28" fill="none">
        <line x1="2" y1="25" x2="122" y2="25" stroke="#1d212a" strokeWidth="1" />
        <line x1="66" y1="4" x2="66" y2="25" stroke="#262a34" strokeWidth="1" strokeDasharray="2 2" />
        <path d={path} stroke={stroke} strokeWidth="1.75" strokeLinecap="round" />
        <circle cx="66" cy={hasDrops ? dipY : 15} r="2.5" fill={stroke} />
      </svg>
    </div>
  );
}

export default function RunsListPanel({
  runs,
  selectedRunId,
  flags,
  quickBusy,
  onInspectRun,
  onOpenSwitches,
  onTriggerSingle,
  onTriggerCompare,
}: RunsListPanelProps) {
  const [strategyFilter, setStrategyFilter] = useState<StrategyFilter>("all");
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortOrder, setSortOrder] = useState<SortOrder>("loaded");
  const [copiedCli, setCopiedCli] = useState(false);

  const agg = useMemo(() => aggregateRunsTelemetry(runs), [runs]);
  const sandboxCount = useMemo(
    () => runs.filter((r) => r.origin === "dev_sandbox").length,
    [runs],
  );
  const sharedCount = runs.length - sandboxCount;

  const strategyCounts = useMemo(() => {
    const map: Record<string, number> = { all: runs.length };
    for (const r of runs) {
      map[r.assigned_mode] = (map[r.assigned_mode] ?? 0) + 1;
    }
    return map;
  }, [runs]);

  const filteredRuns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = runs.filter((r) => {
      if (strategyFilter !== "all" && r.assigned_mode !== strategyFilter) return false;
      if (sourceFilter === "dev_sandbox" && r.origin !== "dev_sandbox") return false;
      if (sourceFilter === "measured" && (r.origin !== "shared_api" || r.synthetic)) return false;
      if (sourceFilter === "synthetic" && (!r.synthetic || r.origin === "dev_sandbox")) return false;
      if (!q) return true;
      return (
        r.run_id.toLowerCase().includes(q) ||
        r.assigned_mode.toLowerCase().includes(q) ||
        r.profile.toLowerCase().includes(q)
      );
    });

    if (sortOrder === "drops") {
      return [...list].sort((a, b) => b.requests_failed - a.requests_failed);
    }
    if (sortOrder === "volume") {
      return [...list].sort((a, b) => b.requests_total - a.requests_total);
    }
    return list;
  }, [runs, strategyFilter, sourceFilter, searchQuery, sortOrder]);

  const zeroDropPct = agg.zeroDropRate !== null ? Math.round(agg.zeroDropRate * 100) : 0;
  const survivalPct =
    agg.requestSurvivalRate !== null ? Math.round(agg.requestSurvivalRate * 100) : 0;

  const cliCommand = "make demo-offline";
  const handleCopyCli = async () => {
    try {
      await navigator.clipboard.writeText(cliCommand);
      setCopiedCli(true);
      window.setTimeout(() => setCopiedCli(false), 1800);
    } catch {
      setCopiedCli(false);
    }
  };

  return (
    <div className="ot-view">
      {/* Page Header Row (Stitch Screen 1) */}
      <div className="ot-page-header">
        <div className="ot-page-header-left">
          <nav className="ot-breadcrumbs" aria-label="Breadcrumbs">
            <ol>
              <li>
                <a
                  href="#runs"
                  onClick={(e) => {
                    e.preventDefault();
                    setStrategyFilter("all");
                    setSourceFilter("all");
                  }}
                >
                  Dr Doom
                </a>
              </li>
              <li>
                <a
                  href="#switches"
                  onClick={(e) => {
                    e.preventDefault();
                    onOpenSwitches();
                  }}
                >
                  {flags.shutdown_mode}
                </a>
              </li>
              <li>
                <a href="#runs-list" aria-current="page" onClick={(e) => e.preventDefault()}>
                  Rollout Rehearsals
                </a>
              </li>
            </ol>
          </nav>
          <h1 className="ot-page-title">Rollout Rehearsals</h1>
          <p className="ot-page-sub">
            Local sandbox executions (<code className="ot-code-inline">:8001</code>) and recorded
            runs from the shared FastAPI backend (<code className="ot-code-inline">:8000</code>).
          </p>
        </div>

        <div className="ot-page-actions">
          <label className="visually-hidden" htmlFor="runs-search-input">
            Filter runs
          </label>
          <input
            id="runs-search-input"
            type="search"
            className="ot-input"
            placeholder="Filter run ID, mode..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            style={{ inlineSize: "190px" }}
          />
          <button
            type="button"
            className="ot-btn"
            onClick={onOpenSwitches}
          >
            Feature Switches
          </button>
          <button
            type="button"
            className="ot-btn"
            disabled={quickBusy !== null}
            onClick={onTriggerCompare}
          >
            {quickBusy === "compare" ? "Comparing..." : "Compare All 4"}
          </button>
          <button
            type="button"
            className="ot-btn ot-btn-primary"
            disabled={quickBusy !== null}
            onClick={onTriggerSingle}
          >
            {quickBusy === "single" ? "Running..." : "Trigger Rehearsal"}
          </button>
        </div>
      </div>

      {/* Strategy Segmented Tabs + Source & Sort Controls */}
      <div className="ot-filter-bar" role="region" aria-label="Filter rollout rehearsals">
        <div className="ot-segmented" role="group" aria-label="Strategy filter">
          {STRATEGY_FILTERS.map((strat) => (
            <button
              key={strat}
              type="button"
              className="ot-seg-btn"
              aria-pressed={strategyFilter === strat}
              onClick={() => setStrategyFilter(strat)}
            >
              {strat === "all"
                ? `all_strategies (${runs.length})`
                : `${strat} (${strategyCounts[strat] ?? 0})`}
            </button>
          ))}
        </div>

        <div className="ot-page-actions">
          <label className="visually-hidden" htmlFor="runs-source-filter">
            Source filter
          </label>
          <select
            id="runs-source-filter"
            className="ot-select"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value as SourceFilter)}
          >
            <option value="all">Source: All</option>
            <option value="dev_sandbox">Sandbox (:8001)</option>
            <option value="measured">Measured (:8000)</option>
            <option value="synthetic">Synthetic Fixture</option>
          </select>

          <label className="visually-hidden" htmlFor="runs-sort-select">
            Sort runs
          </label>
          <select
            id="runs-sort-select"
            className="ot-select"
            value={sortOrder}
            onChange={(e) => setSortOrder(e.target.value as SortOrder)}
          >
            <option value="loaded">Sort: Latest</option>
            <option value="drops">Sort: Most Dropped</option>
            <option value="volume">Sort: Request Volume</option>
          </select>
        </div>
      </div>

      {/* 4 Quiet Obsidian KPI Cards */}
      <section className="ot-kpi-grid-4" aria-label="Aggregate rollout metrics">
        <article className="ot-kpi-card">
          <div className="ot-kpi-top">
            <span className="ot-label-upper">Total Rehearsals</span>
            <span className="ot-badge">{agg.scorableRuns} with traffic</span>
          </div>
          <div className="ot-kpi-figure-row">
            <span className="ot-kpi-figure">{agg.totalRuns}</span>
            <span className="ot-kpi-unit">executions</span>
          </div>
          <div className="ot-kpi-foot">
            <span>sandbox: {sandboxCount}</span>
            <span>shared :8000: {sharedCount}</span>
          </div>
        </article>

        <article className="ot-kpi-card">
          <div className="ot-kpi-top">
            <span className="ot-label-upper">Zero-Drop Pass Rate</span>
            <span className="mono" style={{ fontSize: "11px", color: "var(--emerald)" }}>
              target 100%
            </span>
          </div>
          <div className="ot-kpi-figure-row">
            <span className={`ot-kpi-figure ${agg.zeroDropRuns > 0 ? "tone-ok" : ""}`}>
              {agg.zeroDropRate !== null ? formatPct(agg.zeroDropRate) : "N/A"}
            </span>
            <span className="ot-kpi-unit">
              {agg.zeroDropRuns}/{agg.scorableRuns} clean
            </span>
          </div>
          <div className="ot-progress-line">
            <div className="ot-progress-fill" style={{ inlineSize: `${zeroDropPct}%` }} />
          </div>
        </article>

        <article className="ot-kpi-card">
          <div className="ot-kpi-top">
            <span className="ot-label-upper">Request Survival</span>
            <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
              {agg.totalRequests} offered
            </span>
          </div>
          <div className="ot-kpi-figure-row">
            <span className="ot-kpi-figure">
              {agg.requestSurvivalRate !== null ? formatPct(agg.requestSurvivalRate) : "N/A"}
            </span>
            <span className="ot-kpi-unit">{agg.totalCompleted} ok</span>
          </div>
          <div className="ot-kpi-foot">
            <span>completed: {agg.totalCompleted}</span>
            <span>unobserved: {agg.totalUnobserved}</span>
          </div>
        </article>

        <article className="ot-kpi-card">
          <div className="ot-kpi-top">
            <span className="ot-label-upper">Dropped Requests</span>
            <span
              className="mono"
              style={{
                fontSize: "11px",
                color: agg.worstDropRun ? "var(--rose)" : "var(--emerald)",
              }}
            >
              {agg.worstDropRun ? `worst: ${agg.worstDropRun.requests_failed}` : "0 drops"}
            </span>
          </div>
          <div className="ot-kpi-figure-row">
            <span className={`ot-kpi-figure ${agg.totalFailed > 0 ? "tone-fail" : "tone-ok"}`}>
              {agg.totalFailed}
            </span>
            <span className="ot-kpi-unit">
              {agg.worstDropRun ? agg.worstDropRun.run_id : "all clean"}
            </span>
          </div>
          <div className="ot-kpi-foot">
            <span>runs w/ drops: {agg.runsWithDrops}</span>
            <span>{survivalPct}% survived</span>
          </div>
        </article>
      </section>

      {/* Rehearsal Execution Log (Horizontal Rows matching Stitch Screen 1) */}
      <section className="ot-log-panel" aria-labelledby="execution-log-heading">
        <div className="ot-log-panel-head">
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            <span id="execution-log-heading" className="ot-label-upper">
              Rehearsal Execution Log
            </span>
            <span className="mono" style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
              Showing {filteredRuns.length} of {runs.length} runs
            </span>
          </div>
          <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
            active flag: {flags.shutdown_mode} ({flags.profile})
          </span>
        </div>

        {filteredRuns.length === 0 ? (
          <div style={{ padding: "24px 18px" }}>
            <p className="ot-hint">
              {runs.length === 0
                ? "No runs recorded yet. Click Trigger Rehearsal above, or start the shared backend with `make api`."
                : "No runs match your current strategy or source filters."}
            </p>
          </div>
        ) : (
          <div>
            {filteredRuns.map((r) => {
              const isSelected = r.run_id === selectedRunId;
              const total = Math.max(1, r.requests_total);
              const survivedPct = ((r.requests_completed / total) * 100).toFixed(
                r.requests_failed > 0 ? 1 : 0,
              );
              const clean =
                r.requests_total > 0 && r.requests_failed === 0 && r.requests_unobserved === 0;
              const hasDrops = r.requests_failed > 0;

              return (
                <article
                  key={r.run_id}
                  className={`ot-run-row ${isSelected ? "is-selected" : ""}`}
                >
                  <div className="ot-run-row-id">
                    <div
                      className={`ot-run-status-icon ${
                        hasDrops ? "tone-fail" : !clean ? "tone-warn" : ""
                      }`}
                      aria-hidden="true"
                    >
                      {clean ? "✓" : hasDrops ? "!" : "?"}
                    </div>
                    <div className="ot-run-meta">
                      <div className="ot-run-title-line">
                        <span className="ot-run-id-text">{r.run_id}</span>
                        <span
                          className={`ot-badge ${
                            r.origin === "dev_sandbox"
                              ? "ot-badge-sky"
                              : r.synthetic
                                ? "ot-badge-warn"
                                : "ot-badge-ok"
                          }`}
                        >
                          {r.origin === "dev_sandbox"
                            ? "SANDBOX"
                            : r.synthetic
                              ? "SYNTHETIC"
                              : "MEASURED"}
                        </span>
                        <span className="ot-badge">{r.assigned_mode}</span>
                      </div>
                      <span className="ot-run-sub-line">
                        profile: {r.profile} · state: {r.state} · {r.requests_total} reqs
                      </span>
                    </div>
                  </div>

                  <ShutdownCurve
                    completed={r.requests_completed}
                    failed={r.requests_failed}
                    total={r.requests_total}
                  />

                  <div className="ot-col-metric">
                    <span className="ot-col-metric-label">Completed</span>
                    <span className="ot-col-metric-val tone-ok">
                      {r.requests_completed}{" "}
                      <span style={{ color: "var(--text-muted)", fontSize: "11px" }}>200</span>
                    </span>
                  </div>

                  <div className="ot-col-metric">
                    <span className="ot-col-metric-label">Failed</span>
                    <span className={`ot-col-metric-val ${hasDrops ? "tone-fail" : ""}`}>
                      {r.requests_failed}
                    </span>
                  </div>

                  <div className="ot-col-metric">
                    <span className="ot-col-metric-label">Unobserved</span>
                    <span
                      className={`ot-col-metric-val ${
                        r.requests_unobserved > 0 ? "tone-warn" : ""
                      }`}
                    >
                      {r.requests_unobserved}
                    </span>
                  </div>

                  <div className="ot-run-row-end">
                    <span
                      className={`ot-badge ${
                        clean ? "ot-badge-ok" : hasDrops ? "ot-badge-fail" : "ot-badge-warn"
                      }`}
                    >
                      <span
                        className={`ot-status-pip ${
                          clean ? "" : hasDrops ? "is-fail" : "is-warn"
                        }`}
                        aria-hidden="true"
                      />
                      {clean
                        ? "100% SURVIVED"
                        : hasDrops
                          ? `${r.requests_failed} DROPPED (${survivedPct}%)`
                          : `${r.requests_unobserved} UNOBS`}
                    </span>
                    <button
                      type="button"
                      className="ot-btn ot-btn-ghost ot-btn-sm"
                      onClick={() => onInspectRun(r.run_id)}
                    >
                      Trace &rarr;
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* Bottom Quiet CLI Strip */}
      <div className="ot-cli-bar">
        <span>
          <span style={{ color: "var(--emerald)" }}>$</span>{" "}
          <span style={{ color: "var(--text-primary)" }}>{cliCommand}</span>{" "}
          <span style={{ color: "var(--text-muted)" }}>
            — generate measured offline kind rollout artifacts for :8000
          </span>
        </span>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => void handleCopyCli()}>
          {copiedCli ? "Copied" : "Copy"}
        </button>
      </div>
    </div>
  );
}
