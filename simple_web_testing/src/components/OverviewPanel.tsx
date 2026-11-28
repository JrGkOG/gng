import { useState } from "react";
import type { CSSProperties } from "react";
import {
  probeStartRun,
  type Fetched,
  type HealthStatus,
  type Results,
  type RunList,
} from "../api";

interface OverviewPanelProps {
  health: Fetched<HealthStatus> | null;
  runs: Fetched<RunList> | null;
  results: Fetched<Results> | null;
  onInspectRun: (runId: string) => void;
  onOpenResults: () => void;
  onOpenGuide: () => void;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

export default function OverviewPanel({
  health,
  runs,
  results,
  onInspectRun,
  onOpenResults,
  onOpenGuide,
}: OverviewPanelProps) {
  const [probeResult, setProbeResult] = useState<Fetched<unknown> | null>(null);
  const [probing, setProbing] = useState(false);

  const runList = runs?.ok ? runs.data.runs : [];
  const totalScheduled = runList.reduce((acc, r) => acc + r.requests_total, 0);
  const totalCompleted = runList.reduce((acc, r) => acc + r.requests_completed, 0);
  const totalFailed = runList.reduce((acc, r) => acc + r.requests_failed, 0);
  const totalUnobserved = runList.reduce((acc, r) => acc + r.requests_unobserved, 0);
  const syntheticRunCount = runList.filter((r) => r.synthetic).length;
  const envList = results?.ok ? results.data.environments : [];

  const handleProbePost = async () => {
    setProbing(true);
    const res = await probeStartRun();
    setProbeResult(res);
    setProbing(false);
  };

  return (
    <div className="nb-panel-inner">
      {syntheticRunCount > 0 && (
        <div className="nb-alert" role="note">
          <span>
            <strong>[SYNTHETIC DATA]</strong> {syntheticRunCount} of {runList.length} loaded run(s)
            are synthetic fixtures. Run <code className="nb-code-inline">make demo-offline</code>{" "}
            then restart <code className="nb-code-inline">make api</code> to inspect measured{" "}
            <code className="nb-code-inline">kind</code> evidence.
          </span>
        </div>
      )}

      {runs && !runs.ok && (
        <div className="nb-alert nb-alert--error" role="alert">
          <span>
            <strong>[API ERROR]</strong> Could not load <code className="nb-code-inline">/api/v1/runs</code>:{" "}
            <span className="mono">{runs.error}</span>. Start the FastAPI backend with{" "}
            <code className="nb-code-inline">make api</code> (port 8000).
          </span>
        </div>
      )}

      {/* Top KPI Summary Strip */}
      <section aria-labelledby="overview-kpi-heading">
        <h2 id="overview-kpi-heading" className="visually-hidden">
          Aggregate Rollout Metrics
        </h2>
        <div className="grid-kpi">
          <article className="kpi-card">
            <span className="kpi-label">Loaded Runs</span>
            <span className="kpi-value num">{runList.length}</span>
            <span className="kpi-hint">
              {syntheticRunCount > 0 ? `${syntheticRunCount} synthetic` : "All measured"}
            </span>
          </article>

          <article className="kpi-card">
            <span className="kpi-label">Scheduled Requests</span>
            <span className="kpi-value num">{totalScheduled}</span>
            <span className="kpi-hint">Total offered workload</span>
          </article>

          <article className="kpi-card" style={{ background: "var(--green)" }}>
            <span className="kpi-label">Completed (Confirmed)</span>
            <span className="kpi-value num">{totalCompleted}</span>
            <span className="kpi-hint">
              {totalScheduled > 0
                ? `${((totalCompleted / totalScheduled) * 100).toFixed(1)}% of scheduled`
                : "No requests"}
            </span>
          </article>

          <article
            className="kpi-card"
            style={{ background: totalFailed > 0 ? "var(--red)" : "var(--surface)" }}
          >
            <span className="kpi-label">Failed (Confirmed)</span>
            <span className="kpi-value num">{totalFailed}</span>
            <span className="kpi-hint">Verified drops / 5xx / resets</span>
          </article>

          <article
            className="kpi-card"
            style={{ background: totalUnobserved > 0 ? "var(--amber)" : "var(--surface)" }}
          >
            <span className="kpi-label">Unobserved (Unknown)</span>
            <span className="kpi-value num">{totalUnobserved}</span>
            <span className="kpi-hint">Never counted as pass or fail</span>
          </article>

          <article className="kpi-card" style={{ background: "var(--cyan)" }}>
            <span className="kpi-label">Results Environments</span>
            <span className="kpi-value num">{envList.length}</span>
            <span className="kpi-hint">
              {results?.ok
                ? `${results.data.protocol_version}${results.data.synthetic ? " (synthetic)" : ""}`
                : "Unavailable"}
            </span>
          </article>
        </div>
      </section>

      {/* Runs Table Quick-Overview */}
      <article className="nb-card">
        <header>
          <h2>All Runs From GET /api/v1/runs</h2>
          <div className="filter-bar">
            <button type="button" className="nb-btn" onClick={onOpenResults}>
              View Experiment Results
            </button>
            <button type="button" className="nb-btn" onClick={onOpenGuide}>
              Read Architecture Guide
            </button>
          </div>
        </header>

        {runList.length === 0 ? (
          <p className="mono">
            No run records available yet. Check API status below or run{" "}
            <code className="nb-code-inline">make demo-offline</code>.
          </p>
        ) : (
          <div
            tabIndex={0}
            role="region"
            aria-labelledby="overview-runs-caption"
            className="table-wrapper"
          >
            <table className="nb-table">
              <caption id="overview-runs-caption">
                Run records returned by FastAPI (completed, failed, and unobserved kept separate)
              </caption>
              <thead>
                <tr>
                  <th scope="col">Run ID</th>
                  <th scope="col">State</th>
                  <th scope="col">Data Type</th>
                  <th scope="col">Profile</th>
                  <th scope="col">Assigned Mode</th>
                  <th scope="col">Scheduled</th>
                  <th scope="col">Completed</th>
                  <th scope="col">Failed</th>
                  <th scope="col">Unobserved</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {runList.map((run) => (
                  <tr key={run.run_id}>
                    <th scope="row">{run.run_id}</th>
                    <td style={colLabel("State")}>
                      <span
                        className={`nb-badge ${
                          run.state === "completed"
                            ? "nb-badge--ok"
                            : run.state === "error"
                              ? "nb-badge--fail"
                              : "nb-badge--warn"
                        }`}
                      >
                        {run.state}
                      </span>
                    </td>
                    <td style={colLabel("Data Type")}>
                      <span
                        className={`nb-badge ${run.synthetic ? "nb-badge--warn" : "nb-badge--info"}`}
                      >
                        {run.synthetic ? "SYNTHETIC" : "MEASURED"}
                      </span>
                    </td>
                    <td className="mono" style={colLabel("Profile")}>
                      {run.profile}
                    </td>
                    <td className="mono" style={colLabel("Assigned Mode")}>
                      {run.assigned_mode}
                    </td>
                    <td className="mono num" style={colLabel("Scheduled")}>
                      {run.requests_total}
                    </td>
                    <td className="mono num" style={colLabel("Completed")}>
                      {run.requests_completed}
                    </td>
                    <td className="mono num" style={colLabel("Failed")}>
                      {run.requests_failed}
                    </td>
                    <td className="mono num" style={colLabel("Unobserved")}>
                      {run.requests_unobserved}
                    </td>
                    <td style={colLabel("Action")}>
                      <button
                        type="button"
                        className="nb-btn nb-btn--primary"
                        onClick={() => onInspectRun(run.run_id)}
                      >
                        Inspect {run.run_id}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </article>

      {/* Live API Endpoint Diagnostics */}
      <article className="nb-card">
        <header>
          <h2>Live Backend Endpoint Diagnostics</h2>
          <button
            type="button"
            className="nb-btn"
            onClick={handleProbePost}
            disabled={probing}
          >
            {probing ? "Probing..." : "Test POST /api/v1/runs (Expect 501)"}
          </button>
        </header>

        <div
          tabIndex={0}
          role="region"
          aria-labelledby="api-diag-caption"
          className="table-wrapper"
        >
          <table className="nb-table">
            <caption id="api-diag-caption">
              Live status of every FastAPI v1 route proxied by Simple Testing UI
            </caption>
            <thead>
              <tr>
                <th scope="col">Endpoint</th>
                <th scope="col">Purpose</th>
                <th scope="col">HTTP Status</th>
                <th scope="col">Latency</th>
                <th scope="col">Summary</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">GET /health</th>
                <td style={colLabel("Purpose")}>Backend liveness probe</td>
                <td style={colLabel("HTTP Status")}>
                  <span className={`nb-badge ${health?.ok ? "nb-badge--ok" : "nb-badge--fail"}`}>
                    {health ? (health.status ?? "UNREACHABLE") : "PENDING"}
                  </span>
                </td>
                <td className="mono num" style={colLabel("Latency")}>
                  {health ? `${health.latencyMs} ms` : "—"}
                </td>
                <td className="mono" style={colLabel("Summary")}>
                  {health?.ok ? `status=${health.data.status}` : (health?.error ?? "Checking...")}
                </td>
              </tr>

              <tr>
                <th scope="row">GET /api/v1/runs</th>
                <td style={colLabel("Purpose")}>List RunSummary items from DR_DOOM_RUNS_DIR</td>
                <td style={colLabel("HTTP Status")}>
                  <span className={`nb-badge ${runs?.ok ? "nb-badge--ok" : "nb-badge--fail"}`}>
                    {runs ? (runs.status ?? "UNREACHABLE") : "PENDING"}
                  </span>
                </td>
                <td className="mono num" style={colLabel("Latency")}>
                  {runs ? `${runs.latencyMs} ms` : "—"}
                </td>
                <td className="mono" style={colLabel("Summary")}>
                  {runs?.ok
                    ? `schema_version=${runs.data.schema_version}, count=${runs.data.runs.length}`
                    : (runs?.error ?? "Checking...")}
                </td>
              </tr>

              <tr>
                <th scope="row">GET /api/v1/results</th>
                <td style={colLabel("Purpose")}>C06 §7 experiment results & decisions</td>
                <td style={colLabel("HTTP Status")}>
                  <span className={`nb-badge ${results?.ok ? "nb-badge--ok" : "nb-badge--fail"}`}>
                    {results ? (results.status ?? "UNREACHABLE") : "PENDING"}
                  </span>
                </td>
                <td className="mono num" style={colLabel("Latency")}>
                  {results ? `${results.latencyMs} ms` : "—"}
                </td>
                <td className="mono" style={colLabel("Summary")}>
                  {results?.ok
                    ? `protocol=${results.data.protocol_version}, envs=${results.data.environments.length}, synthetic=${results.data.synthetic}`
                    : (results?.error ?? "Checking...")}
                </td>
              </tr>

              <tr>
                <th scope="row">POST /api/v1/runs</th>
                <td style={colLabel("Purpose")}>Run trigger stub (intentionally 501 start_not_wired)</td>
                <td style={colLabel("HTTP Status")}>
                  <span
                    className={`nb-badge ${
                      probeResult
                        ? probeResult.status === 501
                          ? "nb-badge--info"
                          : "nb-badge--warn"
                        : ""
                    }`}
                  >
                    {probeResult ? (probeResult.status ?? "UNREACHABLE") : "NOT PROBED"}
                  </span>
                </td>
                <td className="mono num" style={colLabel("Latency")}>
                  {probeResult ? `${probeResult.latencyMs} ms` : "—"}
                </td>
                <td className="mono" style={colLabel("Summary")}>
                  {probeResult
                    ? probeResult.ok
                      ? "Unexpected 2xx"
                      : `${probeResult.error} (expected 501 while CLI drives runs)`
                    : "Click button above to verify 501 contract"}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>
    </div>
  );
}
