import { useState } from "react";
import type { CSSProperties } from "react";
import {
  buildTimeline,
  computeRolloutClocks,
  computeRunMetrics,
  formatMs,
  formatPct,
  requestDurationMs,
  type Fetched,
  type RunRecord,
  type RunSummary,
} from "../api";

interface RunsPanelProps {
  runs: RunSummary[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  runDetail: Fetched<RunRecord> | null;
}

type OutcomeFilter = "all" | "completed" | "failed" | "unobserved";

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

export default function RunsPanel({
  runs,
  selectedRunId,
  onSelectRun,
  runDetail,
}: RunsPanelProps) {
  const [filter, setFilter] = useState<OutcomeFilter>("all");
  const [showRawJson, setShowRawJson] = useState(false);

  const run = runDetail?.ok ? runDetail.data : null;
  const metrics = run ? computeRunMetrics(run) : null;
  const clocks = run ? computeRolloutClocks(run.rollout) : null;
  const timelineEntries = run ? buildTimeline(run) : [];
  const oldPodSet = new Set(run?.rollout?.old_pod_uids ?? []);

  const filteredRequests = run
    ? run.requests.filter((r) => filter === "all" || r.outcome === filter)
    : [];

  const downloadHref = run
    ? `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(run, null, 2))}`
    : undefined;

  return (
    <div className="nb-panel-inner">
      {/* Run Selector */}
      <article className="nb-card">
        <header>
          <h2>Select a Run ({runs.length})</h2>
          <span className="nb-badge nb-badge--info">GET /api/v1/runs/&#123;run_id&#125;</span>
        </header>

        {runs.length === 0 ? (
          <p className="mono">No runs available from API.</p>
        ) : (
          <div className="run-selector-grid">
            {runs.map((item) => {
              const active = item.run_id === selectedRunId;
              return (
                <button
                  key={item.run_id}
                  type="button"
                  className="run-select-btn"
                  aria-pressed={active}
                  onClick={() => onSelectRun(item.run_id)}
                >
                  <div className="run-select-top">
                    <span>
                      {active ? "[ACTIVE] " : ""}
                      {item.run_id}
                    </span>
                    <span className={`nb-badge ${item.synthetic ? "nb-badge--warn" : "nb-badge--info"}`}>
                      {item.synthetic ? "SYNTHETIC" : "REAL"}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: "0.82rem" }}>
                    {item.profile} · {item.assigned_mode} · state={item.state}
                  </div>
                  <div className="run-select-counts">
                    <span className="nb-badge nb-badge--ok">OK: {item.requests_completed}</span>
                    <span
                      className={`nb-badge ${item.requests_failed > 0 ? "nb-badge--fail" : ""}`}
                    >
                      FAIL: {item.requests_failed}
                    </span>
                    <span
                      className={`nb-badge ${item.requests_unobserved > 0 ? "nb-badge--amber" : ""}`}
                    >
                      UNOBS: {item.requests_unobserved}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </article>

      {runDetail && !runDetail.ok && (
        <div className="nb-alert nb-alert--error" role="alert">
          <span>
            <strong>[LOAD ERROR]</strong> Could not fetch run details:{" "}
            <span className="mono">{runDetail.error}</span>
          </span>
        </div>
      )}

      {run && metrics && clocks && (
        <>
          {run.synthetic && (
            <div className="nb-alert" role="note">
              <span>
                <strong>[SYNTHETIC FIXTURE]</strong> <code className="nb-code-inline">{run.run_id}</code>{" "}
                is a schema fixture (<code className="nb-code-inline">synthetic: true</code>), not a
                measured Kubernetes rollout.
              </span>
            </div>
          )}

          {/* Request Outcome & Latency KPI Strip */}
          <div className="grid-kpi">
            <article className="kpi-card">
              <span className="kpi-label">Scheduled</span>
              <span className="kpi-value num">{metrics.scheduled}</span>
              <span className="kpi-hint">Seed {run.seed} ({run.profile})</span>
            </article>
            <article className="kpi-card" style={{ background: "var(--green)" }}>
              <span className="kpi-label">Completed</span>
              <span className="kpi-value num">{metrics.completed}</span>
              <span className="kpi-hint">Rate: {formatPct(metrics.completionRate)}</span>
            </article>
            <article
              className="kpi-card"
              style={{ background: metrics.failed > 0 ? "var(--red)" : "var(--surface)" }}
            >
              <span className="kpi-label">Confirmed Failed</span>
              <span className="kpi-value num">{metrics.failed}</span>
              <span className="kpi-hint">Rate: {formatPct(metrics.failureRate)}</span>
            </article>
            <article
              className="kpi-card"
              style={{ background: metrics.unobserved > 0 ? "var(--amber)" : "var(--surface)" }}
            >
              <span className="kpi-label">Unobserved</span>
              <span className="kpi-value num">{metrics.unobserved}</span>
              <span className="kpi-hint">Missing client/server outcome</span>
            </article>
            <article className="kpi-card" style={{ background: "var(--cyan)" }}>
              <span className="kpi-label">Observed Latency (p50 / p95)</span>
              <span className="kpi-value num" style={{ fontSize: "1.25rem" }}>
                {metrics.latency.medianMs !== null
                  ? `${metrics.latency.medianMs} / ${metrics.latency.p95Ms} ms`
                  : "N/A"}
              </span>
              <span className="kpi-hint">
                {metrics.latency.observedCount > 0
                  ? `min ${metrics.latency.minMs} ms · max ${metrics.latency.maxMs} ms`
                  : "No completed durations"}
              </span>
            </article>
          </div>

          {/* 3-Column Spec Summary: Assignment/Provenance + Dual Rollout Clocks + Client Settings */}
          <div className="grid-2">
            {/* Assignment & Applied Mode */}
            <article className="nb-card">
              <header>
                <h3>Assignment, Applied Mode & Exclusions</h3>
                {metrics.modeMatchesAssigned === true ? (
                  <span className="nb-badge nb-badge--ok">[MATCH] Assigned == Applied</span>
                ) : metrics.modeMatchesAssigned === false ? (
                  <span className="nb-badge nb-badge--fail">[MISMATCH] Mode Differs</span>
                ) : (
                  <span className="nb-badge nb-badge--warn">[UNKNOWN] Applied Not Observed</span>
                )}
              </header>
              <dl className="spec-grid">
                <div className="spec-item">
                  <dt>Run ID</dt>
                  <dd>{run.run_id}</dd>
                </div>
                <div className="spec-item">
                  <dt>State</dt>
                  <dd>{run.state}</dd>
                </div>
                <div className="spec-item">
                  <dt>Identity</dt>
                  <dd>{run.assignment.identity}</dd>
                </div>
                <div className="spec-item">
                  <dt>Assigned Mode</dt>
                  <dd>{run.assignment.assigned_mode}</dd>
                </div>
                <div className="spec-item">
                  <dt>Applied Mode(s)</dt>
                  <dd>{metrics.appliedModes.length > 0 ? metrics.appliedModes.join(", ") : "not observed"}</dd>
                </div>
                <div className="spec-item">
                  <dt>Exclusions</dt>
                  <dd>{run.exclusions.length > 0 ? run.exclusions.join(", ") : "none"}</dd>
                </div>
                <div className="spec-item">
                  <dt>Errors</dt>
                  <dd>{run.errors.length > 0 ? run.errors.join("; ") : "none"}</dd>
                </div>
                <div className="spec-item">
                  <dt>Error Kinds</dt>
                  <dd>
                    {Object.keys(metrics.errorKinds).length > 0
                      ? Object.entries(metrics.errorKinds)
                          .map(([k, v]) => `${k}:${v}`)
                          .join(", ")
                      : "none"}
                  </dd>
                </div>
              </dl>
            </article>

            {/* Two Rollout Clocks */}
            <article className="nb-card">
              <header>
                <h3>Two Rollout Clocks (B06)</h3>
                {clocks.guardrailOver60s === false ? (
                  <span className="nb-badge nb-badge--ok">[PASS] Guardrail &le; 60 s</span>
                ) : clocks.guardrailOver60s === true ? (
                  <span className="nb-badge nb-badge--fail">[OVER] Guardrail &gt; 60 s</span>
                ) : (
                  <span className="nb-badge nb-badge--warn">[INCOMPLETE] Missing Clock</span>
                )}
              </header>
              <dl className="spec-grid">
                <div className="spec-item">
                  <dt>Old Pod UID(s)</dt>
                  <dd>{run.rollout?.old_pod_uids.join(", ") || "none"}</dd>
                </div>
                <div className="spec-item">
                  <dt>Planned Offset</dt>
                  <dd>{formatMs(run.rollout?.planned_offset_ms ?? null)}</dd>
                </div>
                <div className="spec-item">
                  <dt>Patch Ack Offset</dt>
                  <dd>{formatMs(clocks.patchAckMs)}</dd>
                </div>
                <div className="spec-item">
                  <dt>Deployment Complete</dt>
                  <dd>{formatMs(clocks.deploymentCompleteMs)}</dd>
                </div>
                <div className="spec-item">
                  <dt>Guardrail Complete</dt>
                  <dd>{formatMs(clocks.guardrailCompleteMs)}</dd>
                </div>
                <div className="spec-item">
                  <dt>Deploy Duration</dt>
                  <dd>{formatMs(clocks.deploymentDurationMs)}</dd>
                </div>
                <div className="spec-item" style={{ background: "var(--yellow)" }}>
                  <dt>Primary Guardrail Clock</dt>
                  <dd>{formatMs(clocks.guardrailDurationMs)}</dd>
                </div>
                <div className="spec-item">
                  <dt>Artifacts Recorded</dt>
                  <dd>{run.artifacts.length > 0 ? run.artifacts.join(", ") : "none"}</dd>
                </div>
              </dl>
            </article>
          </div>

          {/* Client Settings */}
          <article className="nb-card">
            <header>
              <h3>Frozen Client Settings (HTTP/1.1 Policy)</h3>
              <span className="nb-badge nb-badge--lilac">
                {run.client_settings.max_keepalive_connections === 0
                  ? "NON-POOLED (keep-alive 0)"
                  : `POOLED (keep-alive ${run.client_settings.max_keepalive_connections})`}
              </span>
            </header>
            <dl className="spec-grid">
              <div className="spec-item">
                <dt>HTTP Version</dt>
                <dd>HTTP/{run.client_settings.http_version}</dd>
              </div>
              <div className="spec-item">
                <dt>Concurrency</dt>
                <dd>{run.client_settings.concurrency}</dd>
              </div>
              <div className="spec-item">
                <dt>Max Connections</dt>
                <dd>{run.client_settings.max_connections}</dd>
              </div>
              <div className="spec-item">
                <dt>Max Keep-Alive Conns</dt>
                <dd>{run.client_settings.max_keepalive_connections}</dd>
              </div>
              <div className="spec-item">
                <dt>Client Timeout</dt>
                <dd>{formatMs(run.client_settings.timeout_ms)}</dd>
              </div>
            </dl>
          </article>

          {/* Visual Rollout & Request Span Strip */}
          <article className="nb-card">
            <header>
              <h3>Request & Rollout Window Visualization</h3>
              <div className="filter-bar">
                <span className="nb-badge nb-badge--ok">Green = Completed</span>
                <span className="nb-badge nb-badge--fail">Red = Failed</span>
                <span className="nb-badge nb-badge--amber">Amber = Unobserved</span>
              </div>
            </header>
            <figure style={{ margin: 0 }}>
              <div className="timeline-strip">
                <div className="timeline-axis">
                  <span>0 ms</span>
                  <span>
                    Patch Ack: {clocks.patchAckMs !== null ? `${clocks.patchAckMs} ms` : "N/A"} |
                    Deploy: {clocks.deploymentCompleteMs !== null ? `${clocks.deploymentCompleteMs} ms` : "N/A"} |
                    Guardrail: {clocks.guardrailCompleteMs !== null ? `${clocks.guardrailCompleteMs} ms` : "N/A"}
                  </span>
                  <span>{metrics.maxTimelineMs} ms</span>
                </div>

                {run.requests.slice(0, 32).map((r) => {
                  const start = r.sent_offset_ms ?? r.offered_offset_ms;
                  const end = r.finished_offset_ms ?? start + r.planned_duration_ms;
                  const leftPct = Math.min(99, (start / metrics.maxTimelineMs) * 100);
                  const widthPct = Math.max(
                    0.8,
                    Math.min(100 - leftPct, ((Math.max(end, start + 1) - start) / metrics.maxTimelineMs) * 100),
                  );
                  const spanCls =
                    r.outcome === "completed"
                      ? "timeline-span--ok"
                      : r.outcome === "failed"
                        ? "timeline-span--fail"
                        : "timeline-span--warn";
                  return (
                    <div
                      key={r.request_id}
                      style={{
                        display: "grid",
                        gridTemplateColumns: "minmax(115px, 165px) 1fr",
                        alignItems: "center",
                        gap: "0.5rem",
                      }}
                    >
                      <span className="mono" style={{ fontSize: "0.75rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {r.request_id}
                      </span>
                      <div className="timeline-track" title={`${r.request_id}: ${r.outcome} (${start}ms -> ${end}ms)`}>
                        <div
                          className={`timeline-span ${spanCls}`}
                          style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                        />
                        {clocks.patchAckMs !== null && (
                          <div
                            className="timeline-marker timeline-marker--patch"
                            style={{ left: `${(clocks.patchAckMs / metrics.maxTimelineMs) * 100}%` }}
                          />
                        )}
                        {clocks.deploymentCompleteMs !== null && (
                          <div
                            className="timeline-marker timeline-marker--deploy"
                            style={{ left: `${(clocks.deploymentCompleteMs / metrics.maxTimelineMs) * 100}%` }}
                          />
                        )}
                        {clocks.guardrailCompleteMs !== null && (
                          <div
                            className="timeline-marker timeline-marker--guardrail"
                            style={{ left: `${(clocks.guardrailCompleteMs / metrics.maxTimelineMs) * 100}%` }}
                          />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              <figcaption className="mono" style={{ fontSize: "0.78rem", marginTop: "0.5rem" }}>
                Showing {Math.min(run.requests.length, 32)} of {run.requests.length} requests.
                Vertical lines mark Patch Ack (red), Deployment Complete (blue), and Primary
                Guardrail Complete (black). Full per-request data is in the semantic table below.
              </figcaption>
            </figure>
          </article>

          {/* Filterable Request Evidence Table */}
          <article className="nb-card">
            <header>
              <h3>Per-Request Evidence ({filteredRequests.length} / {run.requests.length})</h3>
              <div className="filter-bar" role="group" aria-label="Filter requests by outcome">
                {(["all", "completed", "failed", "unobserved"] as OutcomeFilter[]).map((key) => (
                  <button
                    key={key}
                    type="button"
                    className={`nb-btn ${filter === key ? "nb-btn--active" : ""}`}
                    aria-pressed={filter === key}
                    onClick={() => setFilter(key)}
                  >
                    {key.toUpperCase()}
                  </button>
                ))}
              </div>
            </header>

            <div
              tabIndex={0}
              role="region"
              aria-labelledby="requests-table-caption"
              className="table-wrapper"
            >
              <table className="nb-table">
                <caption id="requests-table-caption">
                  Measured and scheduled timestamps per request (null fields indicate unobserved data)
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Request ID</th>
                    <th scope="col">Outcome</th>
                    <th scope="col">HTTP</th>
                    <th scope="col">Error Kind</th>
                    <th scope="col">Pod UID</th>
                    <th scope="col">Offered ms</th>
                    <th scope="col">Planned ms</th>
                    <th scope="col">Sent ms</th>
                    <th scope="col">Accepted ms</th>
                    <th scope="col">Finished ms</th>
                    <th scope="col">Actual Dur</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredRequests.map((req) => {
                    const actual = requestDurationMs(req);
                    return (
                      <tr key={req.request_id}>
                        <th scope="row">{req.request_id}</th>
                        <td style={colLabel("Outcome")}>
                          <span
                            className={`nb-badge ${
                              req.outcome === "completed"
                                ? "nb-badge--ok"
                                : req.outcome === "failed"
                                  ? "nb-badge--fail"
                                  : "nb-badge--amber"
                            }`}
                          >
                            {req.outcome === "completed"
                              ? "[OK] completed"
                              : req.outcome === "failed"
                                ? "[FAIL] failed"
                                : "[UNOBS] unobserved"}
                          </span>
                        </td>
                        <td className="mono num" style={colLabel("HTTP")}>
                          {req.http_status ?? "null"}
                        </td>
                        <td className="mono" style={colLabel("Error Kind")}>
                          {req.error_kind ?? "—"}
                        </td>
                        <td className="mono" style={colLabel("Pod UID")}>
                          {req.pod_uid ?? "null"}
                        </td>
                        <td className="mono num" style={colLabel("Offered ms")}>
                          {req.offered_offset_ms}
                        </td>
                        <td className="mono num" style={colLabel("Planned ms")}>
                          {req.planned_duration_ms}
                        </td>
                        <td className="mono num" style={colLabel("Sent ms")}>
                          {req.sent_offset_ms ?? "null"}
                        </td>
                        <td className="mono num" style={colLabel("Accepted ms")}>
                          {req.accepted_offset_ms ?? "null"}
                        </td>
                        <td className="mono num" style={colLabel("Finished ms")}>
                          {req.finished_offset_ms ?? "null"}
                        </td>
                        <td className="mono num" style={colLabel("Actual Dur")}>
                          {actual !== null ? `${actual} ms` : "N/A"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </article>

          {/* Pod & Endpoint Events + Merged Chronological Timeline */}
          <div className="grid-2">
            <article className="nb-card">
              <header>
                <h3>Pod & Endpoint Lifecycle Events ({run.pod_events.length})</h3>
              </header>
              <div
                tabIndex={0}
                role="region"
                aria-labelledby="pod-events-caption"
                className="table-wrapper"
              >
                <table className="nb-table">
                  <caption id="pod-events-caption">
                    Kubernetes pod readiness, endpoint removal, and preStop shutdown events
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Offset ms</th>
                      <th scope="col">Event Kind</th>
                      <th scope="col">Pod Role</th>
                      <th scope="col">Pod UID</th>
                      <th scope="col">Applied Mode</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...run.pod_events]
                      .sort((a, b) => a.offset_ms - b.offset_ms)
                      .map((ev, idx) => {
                        const isOld = oldPodSet.has(ev.pod_uid);
                        return (
                          <tr key={`${ev.pod_uid}-${ev.kind}-${ev.offset_ms}-${idx}`}>
                            <th scope="row" className="num">
                              {ev.offset_ms} ms
                            </th>
                            <td className="mono" style={colLabel("Event Kind")}>
                              {ev.kind}
                            </td>
                            <td style={colLabel("Pod Role")}>
                              <span
                                className={`nb-badge ${isOld ? "nb-badge--warn" : "nb-badge--info"}`}
                              >
                                {isOld ? "OLD POD" : "NEW POD"}
                              </span>
                            </td>
                            <td className="mono" style={colLabel("Pod UID")}>
                              {ev.pod_uid}
                            </td>
                            <td className="mono" style={colLabel("Applied Mode")}>
                              {ev.applied_mode ?? "—"}
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
            </article>

            <article className="nb-card">
              <header>
                <h3>Merged Event Timeline ({timelineEntries.length})</h3>
              </header>
              <div
                tabIndex={0}
                role="region"
                aria-labelledby="merged-timeline-caption"
                className="table-wrapper"
              >
                <table className="nb-table">
                  <caption id="merged-timeline-caption">
                    Pod and request events ordered by observed offset (unobserved requests listed last)
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Offset</th>
                      <th scope="col">Type</th>
                      <th scope="col">Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {timelineEntries.map((row) => (
                      <tr key={row.id}>
                        <th scope="row" className="num">
                          {row.offsetMs !== null ? `${row.offsetMs} ms` : "unobserved"}
                        </th>
                        <td style={colLabel("Type")}>
                          <span
                            className={`nb-badge ${
                              row.tone === "ok"
                                ? "nb-badge--ok"
                                : row.tone === "fail"
                                  ? "nb-badge--fail"
                                  : row.tone === "info"
                                    ? "nb-badge--info"
                                    : "nb-badge--amber"
                            }`}
                          >
                            {row.badge}
                          </span>
                        </td>
                        <td className="mono" style={colLabel("Details")}>
                          {row.detail}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          </div>

          {/* Raw JSON Inspector & Download */}
          <article className="nb-card nb-card--muted">
            <header>
              <h3>Developer Raw RunRecord JSON</h3>
              <div className="filter-bar">
                <button
                  type="button"
                  className="nb-btn"
                  aria-expanded={showRawJson}
                  onClick={() => setShowRawJson((v) => !v)}
                >
                  {showRawJson ? "Hide Raw JSON" : "Show Raw JSON"}
                </button>
                {downloadHref && (
                  <a
                    className="nb-btn nb-btn--primary"
                    href={downloadHref}
                    download={`run-record-${run.run_id}.json`}
                  >
                    Download JSON
                  </a>
                )}
              </div>
            </header>
            {showRawJson && (
              <pre className="nb-pre">{JSON.stringify(run, null, 2)}</pre>
            )}
          </article>
        </>
      )}
    </div>
  );
}
