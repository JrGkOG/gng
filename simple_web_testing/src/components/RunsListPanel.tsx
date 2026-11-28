import { useMemo, useState } from "react";
import {
  MODE_GUIDE,
  aggregateRunsTelemetry,
  formatPct,
  type RunSummary,
  type ShutdownModeName,
} from "../api";

export interface CombinedRunItem extends RunSummary {
  origin: "shared_api" | "dev_sandbox";
}

interface RunsListPanelProps {
  runs: CombinedRunItem[];
  selectedRunId: string | null;
  onInspectRun: (runId: string) => void;
  onOpenSwitches: () => void;
}

type StrategyFilter = "all" | ShutdownModeName;
type SourceFilter = "all" | "dev_sandbox" | "measured" | "synthetic";
type SortOrder = "loaded" | "drops" | "volume";

const STRATEGY_FILTERS: StrategyFilter[] = [
  "all",
  "none",
  "prestop_sleep",
  "drain_then_exit",
  "sleep_then_drain",
];

export default function RunsListPanel({
  runs,
  selectedRunId,
  onInspectRun,
  onOpenSwitches,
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
    <div className="ot-panel-stack">
      {/* Header + 4 Obsidian Telemetry KPI Blocks */}
      <section className="ot-card ot-card-surface1" aria-labelledby="runs-list-heading">
        <div className="ot-card-head" style={{ borderBlockEnd: 0, paddingBlockEnd: 0 }}>
          <div>
            <p className="ot-section-eyebrow">ROLLOUT REHEARSAL TELEMETRY · LIVE &amp; RECORDED</p>
            <h2 id="runs-list-heading" className="ot-page-title">
              Rollout Runs List
            </h2>
            <p className="ot-card-sub">
              Combines live runs triggered from Feature Switches (:8001) and recorded runs from the
              shared FastAPI backend (:8000)
            </p>
          </div>
          <button type="button" className="ot-btn ot-btn-primary" onClick={onOpenSwitches}>
            + Trigger New Rollout
          </button>
        </div>

        <div className="ot-kpi-grid-4" aria-label="Aggregate runs telemetry">
          <article className="ot-kpi-card tone-cyan">
            <div className="ot-kpi-head">
              <span className="ot-label-sm">TOTAL RUNS LOADED</span>
              <span className="ot-badge ot-badge-cyan">LEDGER</span>
            </div>
            <div className="ot-kpi-value-row">
              <span className="ot-kpi-value">{agg.totalRuns}</span>
              <span className="ot-kpi-delta">{agg.scorableRuns} with traffic</span>
            </div>
            <div className="ot-kpi-sub">
              <span>{sandboxCount} sandbox</span>
              <span>{sharedCount} shared :8000</span>
            </div>
            <div className="ot-meter-track">
              <div
                className="ot-meter-fill tone-cyan"
                style={{ inlineSize: agg.totalRuns > 0 ? "100%" : "0%" }}
              />
            </div>
          </article>

          <article className={`ot-kpi-card ${agg.zeroDropRate === 1 ? "tone-ok" : ""}`}>
            <div className="ot-kpi-head">
              <span className="ot-label-sm">ZERO-DROP PASS RATE</span>
              <span className="ot-badge ot-badge-ok">100% CLEAN</span>
            </div>
            <div className="ot-kpi-value-row">
              <span className="ot-kpi-value">
                {agg.zeroDropRate !== null ? formatPct(agg.zeroDropRate) : "N/A"}
              </span>
              <span className="ot-kpi-delta">
                {agg.zeroDropRuns}/{agg.scorableRuns} runs
              </span>
            </div>
            <div className="ot-kpi-sub">
              <span>{agg.zeroDropRuns} zero-drop</span>
              <span>{agg.runsWithDrops} with drops</span>
            </div>
            <div className="ot-meter-track">
              <div className="ot-meter-fill" style={{ inlineSize: `${zeroDropPct}%` }} />
            </div>
          </article>

          <article className="ot-kpi-card">
            <div className="ot-kpi-head">
              <span className="ot-label-sm">REQUEST SURVIVAL</span>
              <span className="ot-badge">HTTP 200</span>
            </div>
            <div className="ot-kpi-value-row">
              <span className="ot-kpi-value">
                {agg.requestSurvivalRate !== null ? formatPct(agg.requestSurvivalRate) : "N/A"}
              </span>
              <span className="ot-kpi-delta">{agg.totalRequests} offered</span>
            </div>
            <div className="ot-kpi-sub">
              <span>{agg.totalCompleted} saved</span>
              <span>{agg.totalUnobserved} unobserved</span>
            </div>
            <div className="ot-meter-track">
              <div className="ot-meter-fill" style={{ inlineSize: `${survivalPct}%` }} />
            </div>
          </article>

          <article className={`ot-kpi-card ${agg.worstDropRun ? "tone-fail" : "tone-ok"}`}>
            <div className="ot-kpi-head">
              <span className="ot-label-sm">WORST SINGLE-RUN DROP</span>
              <span className={`ot-badge ${agg.worstDropRun ? "ot-badge-fail" : "ot-badge-ok"}`}>
                {agg.worstDropRun ? "DROPPED" : "ZERO DROPS"}
              </span>
            </div>
            <div className="ot-kpi-value-row">
              <span className="ot-kpi-value">
                {agg.worstDropRun ? `${agg.worstDropRun.requests_failed}` : "0"}
              </span>
              <span className="ot-kpi-delta">
                {agg.worstDropRun
                  ? `of ${agg.worstDropRun.requests_total} reqs`
                  : "across loaded runs"}
              </span>
            </div>
            <div className="ot-kpi-sub">
              <span>{agg.worstDropRun ? agg.worstDropRun.assigned_mode : "All loaded runs clean"}</span>
              <span>{agg.totalFailed} total failed</span>
            </div>
            <div className="ot-meter-track">
              <div
                className={`ot-meter-fill ${agg.worstDropRun ? "tone-fail" : ""}`}
                style={{
                  inlineSize: agg.worstDropRun
                    ? `${Math.min(
                        100,
                        Math.round(
                          (agg.worstDropRun.requests_failed /
                            Math.max(1, agg.worstDropRun.requests_total)) *
                            100,
                        ),
                      )}%`
                    : "0%",
                }}
              />
            </div>
          </article>
        </div>
      </section>

      {/* Filter & Search Toolbar */}
      <div className="ot-toolbar" role="region" aria-label="Filter rollout runs">
        <div className="ot-filter-group" role="group" aria-label="Filter by shutdown strategy">
          <span className="ot-label-sm" style={{ marginInlineEnd: "0.25rem" }}>
            STRATEGY:
          </span>
          {STRATEGY_FILTERS.map((strat) => (
            <button
              key={strat}
              type="button"
              className="ot-btn"
              aria-pressed={strategyFilter === strat}
              onClick={() => setStrategyFilter(strat)}
            >
              {strat === "all" ? `All (${runs.length})` : strat}
            </button>
          ))}
        </div>

        <div className="ot-filter-group">
          <label className="visually-hidden" htmlFor="runs-source-filter">
            Filter by run source
          </label>
          <select
            id="runs-source-filter"
            className="ot-select"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value as SourceFilter)}
          >
            <option value="all">Source: All</option>
            <option value="dev_sandbox">Local Sandbox (:8001)</option>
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
            <option value="loaded">Sort: Latest Loaded</option>
            <option value="drops">Sort: Most Dropped</option>
            <option value="volume">Sort: Request Volume</option>
          </select>

          <label className="visually-hidden" htmlFor="runs-search-input">
            Search runs
          </label>
          <input
            id="runs-search-input"
            type="search"
            className="ot-input"
            placeholder="Search run ID, mode..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>
      </div>

      {/* 2-Column Obsidian Run Cards */}
      {filteredRuns.length === 0 ? (
        <section className="ot-card">
          <p className="ot-hint">
            {runs.length === 0
              ? "No rollout runs loaded yet. Use Feature Switches to trigger a live local test, or start the shared FastAPI backend with `make api`."
              : "No runs match your current strategy/source filters."}
          </p>
        </section>
      ) : (
        <section className="ot-runs-grid" aria-label="Rollout run cards">
          {filteredRuns.map((r) => {
            const isSelected = r.run_id === selectedRunId;
            const total = Math.max(1, r.requests_total);
            const okPct = Math.round((r.requests_completed / total) * 100);
            const failPct = Math.round((r.requests_failed / total) * 100);
            const unobsPct = Math.max(0, 100 - okPct - failPct);
            const clean =
              r.requests_total > 0 && r.requests_failed === 0 && r.requests_unobserved === 0;
            const hasDrops = r.requests_failed > 0;
            const guide =
              r.assigned_mode in MODE_GUIDE ? MODE_GUIDE[r.assigned_mode as ShutdownModeName] : null;

            return (
              <article
                key={r.run_id}
                className={`ot-run-card ${isSelected ? "is-selected" : ""} ${
                  hasDrops ? "has-drops" : clean ? "is-clean" : ""
                }`}
              >
                <div className="ot-run-card-head">
                  <span className="ot-run-id">{r.run_id}</span>
                  <div className="ot-filter-group">
                    <span
                      className={`ot-badge ${
                        r.origin === "dev_sandbox"
                          ? "ot-badge-cyan"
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
                    <span
                      className={`ot-badge ${
                        clean ? "ot-badge-ok" : hasDrops ? "ot-badge-fail" : "ot-badge-warn"
                      }`}
                    >
                      {clean
                        ? "0 DROPPED"
                        : hasDrops
                          ? `${r.requests_failed} DROPPED`
                          : `${r.requests_unobserved} UNOBS`}
                    </span>
                  </div>
                </div>

                <div className="ot-filter-group">
                  <span className="ot-code-inline">{r.assigned_mode}</span>
                  <span className="ot-badge">{r.profile}</span>
                  <span className="ot-badge">{r.state}</span>
                </div>

                <div className="ot-run-metrics-row">
                  <div className="ot-mini-metric">
                    <span className="ot-label-sm">COMPLETED</span>
                    <span className="ot-mini-metric-val tone-ok">
                      {r.requests_completed}/{r.requests_total}
                    </span>
                  </div>
                  <div className="ot-mini-metric">
                    <span className="ot-label-sm">FAILED</span>
                    <span
                      className={`ot-mini-metric-val ${
                        r.requests_failed > 0 ? "tone-fail" : ""
                      }`}
                    >
                      {r.requests_failed}
                    </span>
                  </div>
                  <div className="ot-mini-metric">
                    <span className="ot-label-sm">UNOBSERVED</span>
                    <span
                      className={`ot-mini-metric-val ${
                        r.requests_unobserved > 0 ? "tone-warn" : ""
                      }`}
                    >
                      {r.requests_unobserved}
                    </span>
                  </div>
                </div>

                <div
                  className="ot-stacked-bar"
                  role="img"
                  aria-label={`${r.requests_completed} completed, ${r.requests_failed} failed, ${r.requests_unobserved} unobserved`}
                >
                  <div className="ot-bar-seg-ok" style={{ inlineSize: `${okPct}%` }} />
                  <div className="ot-bar-seg-fail" style={{ inlineSize: `${failPct}%` }} />
                  <div className="ot-bar-seg-warn" style={{ inlineSize: `${unobsPct}%` }} />
                </div>

                <div className="ot-run-card-foot">
                  <span className="ot-hint" style={{ fontSize: "11.5px" }}>
                    {guide ? guide.role : "Recorded run"} · {okPct}% ok
                  </span>
                  <button
                    type="button"
                    className="ot-btn ot-btn-secondary"
                    onClick={() => onInspectRun(r.run_id)}
                  >
                    View Timeline &amp; Trace &rarr;
                  </button>
                </div>
              </article>
            );
          })}
        </section>
      )}

      {/* CLI Trigger Reference Strip */}
      <div className="ot-cli-strip">
        <span>
          <span style={{ color: "var(--text-muted)" }}>$</span> {cliCommand}{" "}
          <span style={{ color: "var(--text-muted)" }}>
            # Generate measured offline kind rollout artifacts for :8000
          </span>
        </span>
        <button type="button" className="ot-btn" onClick={() => void handleCopyCli()}>
          {copiedCli ? "Copied!" : "Copy Command"}
        </button>
      </div>
    </div>
  );
}
