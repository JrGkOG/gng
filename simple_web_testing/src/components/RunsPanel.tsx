import { useMemo, useState } from "react";
import type { CSSProperties } from "react";
import {
  MODE_GUIDE,
  buildTimeline,
  computeRolloutClocks,
  computeRunMetrics,
  describeRunVerdict,
  formatMs,
  formatPct,
  requestDurationMs,
  type Fetched,
  type RunRecord,
  type RunSummary,
  type ShutdownModeName,
} from "../api";

export interface CombinedRunItem extends RunSummary {
  origin: "shared_api" | "dev_sandbox";
}

interface RunsPanelProps {
  runs: CombinedRunItem[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  runDetail: Fetched<RunRecord> | null;
  onOpenSwitches: () => void;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

type OutcomeFilter = "all" | "completed" | "failed" | "unobserved";

export default function RunsPanel({
  runs,
  selectedRunId,
  onSelectRun,
  runDetail,
  onOpenSwitches,
}: RunsPanelProps) {
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");

  const record = runDetail?.ok ? runDetail.data : null;
  const metrics = useMemo(() => (record ? computeRunMetrics(record) : null), [record]);
  const clocks = useMemo(
    () => (record ? computeRolloutClocks(record.rollout) : null),
    [record],
  );
  const verdict = useMemo(() => (record ? describeRunVerdict(record) : null), [record]);
  const timeline = useMemo(() => (record ? buildTimeline(record) : []), [record]);

  const filteredRequests = useMemo(() => {
    if (!record) return [];
    const q = searchQuery.trim().toLowerCase();
    return record.requests.filter((r) => {
      if (outcomeFilter !== "all" && r.outcome !== outcomeFilter) return false;
      if (!q) return true;
      return (
        r.request_id.toLowerCase().includes(q) ||
        (r.error_kind ?? "").toLowerCase().includes(q) ||
        (r.pod_uid ?? "").toLowerCase().includes(q) ||
        String(r.http_status ?? "").includes(q)
      );
    });
  }, [record, outcomeFilter, searchQuery]);

  const handleDownloadJson = () => {
    if (!record) return;
    const blob = new Blob([JSON.stringify(record, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `run-record-${record.run_id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const selectedOrigin = runs.find((r) => r.run_id === selectedRunId)?.origin;
  const modeInfo =
    record && record.assignment.assigned_mode in MODE_GUIDE
      ? MODE_GUIDE[record.assignment.assigned_mode as ShutdownModeName]
      : null;

  return (
    <div className="nb-panel-inner">
      {/* Run Selector Strip */}
      <section className="nb-card" aria-labelledby="run-selector-heading">
        <div className="nb-card-head">
          <div>
            <h2 id="run-selector-heading" className="nb-card-title">
              Pick a Rollout Run to Inspect
            </h2>
            <p className="nb-card-sub">
              Shows runs from your manual Feature Switches sandbox AND from the shared FastAPI :8000
              backend
            </p>
          </div>
          <button type="button" className="nb-btn nb-btn-primary" onClick={onOpenSwitches}>
            + Run New Switch Test
          </button>
        </div>

        {runs.length === 0 ? (
          <p className="nb-hint">
            No runs loaded yet. Use the <strong>Feature Switches</strong> tab to run a live local
            test, or start the shared backend with <code className="nb-code-inline">make api</code>.
          </p>
        ) : (
          <div className="run-selector-list">
            {runs.map((r) => {
              const isSelected = r.run_id === selectedRunId;
              const allSaved =
                r.requests_total > 0 && r.requests_failed === 0 && r.requests_unobserved === 0;
              return (
                <button
                  key={r.run_id}
                  type="button"
                  className="run-select-btn"
                  aria-pressed={isSelected}
                  onClick={() => onSelectRun(r.run_id)}
                >
                  <div className="run-select-top">
                    <span className="run-select-id">{r.run_id}</span>
                    <span className={`nb-badge ${allSaved ? "nb-badge-ok" : "nb-badge-fail"}`}>
                      {allSaved ? "0 DROPPED" : `${r.requests_failed} DROPPED`}
                    </span>
                  </div>
                  <div className="run-select-meta">
                    <span>
                      <strong>{r.assigned_mode}</strong> ({r.profile})
                    </span>
                    <span
                      className={`nb-badge ${
                        r.origin === "dev_sandbox"
                          ? "nb-badge-info"
                          : r.synthetic
                            ? "nb-badge-warn"
                            : "nb-badge-ok"
                      }`}
                    >
                      {r.origin === "dev_sandbox"
                        ? "SANDBOX"
                        : r.synthetic
                          ? "FIXTURE"
                          : "MEASURED"}
                    </span>
                  </div>
                  <div className="run-select-meta">
                    <span>
                      Saved {r.requests_completed}/{r.requests_total} · Dropped {r.requests_failed}{" "}
                      · Unknown {r.requests_unobserved}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {selectedRunId && !runDetail && (
        <div className="nb-card">
          <p className="nb-hint">Loading run {selectedRunId}...</p>
        </div>
      )}

      {runDetail && !runDetail.ok && (
        <div className="nb-alert nb-alert-danger" role="alert">
          <span>
            <strong>[LOAD ERROR]</strong> Could not load run{" "}
            <code className="nb-code-inline">{selectedRunId}</code>: {runDetail.error}
          </span>
        </div>
      )}

      {record && metrics && clocks && verdict && (
        <>
          {/* Source / Honesty Banner */}
          {record.synthetic && (
            <div className="nb-alert" role="note">
              <span>
                <strong>[SYNTHETIC FIXTURE]</strong> Example data (not a measured rollout). Flip the
                manual switches in Tab 1 or run <code className="nb-code-inline">make demo-offline</code>{" "}
                for live measurements.
              </span>
            </div>
          )}

          {selectedOrigin === "dev_sandbox" && (
            <div className="nb-alert" role="note">
              <span>
                <strong>[LOCAL DEV SANDBOX · SIMULATED TRAFFIC]</strong> Executed locally on Area
                A&apos;s aiohttp service with time-scaled sleeps so results return in ~1 second (not
                a scored Kubernetes cluster run).
              </span>
            </div>
          )}

          {/* 1. Big Plain-English Verdict */}
          <section className={`nb-verdict-banner tone-${verdict.tone}`}>
            <div>
              <p className="nb-verdict-title">{verdict.headline}</p>
              <p className="nb-verdict-detail">
                {verdict.detail}
                {modeInfo ? ` — ${modeInfo.plainEnglish}` : ""}
              </p>
            </div>
            <span className="nb-badge">
              {record.assignment.assigned_mode} · {record.profile}
            </span>
          </section>

          {/* 2. Simple 4-Card Summary (Human Words First!) */}
          <section className="kpi-grid" aria-label="Plain-English run outcome summary">
            <article className="kpi-card">
              <div className="kpi-label">Saved Requests (Completed)</div>
              <div className="kpi-value">
                {metrics.completed} / {metrics.scheduled}
              </div>
              <div className="kpi-sub">
                {formatPct(metrics.completionRate)} got a clean HTTP 200 OK
              </div>
            </article>
            <article className="kpi-card">
              <div className="kpi-label">Dropped Requests (Failed)</div>
              <div className="kpi-value">{metrics.failed}</div>
              <div className="kpi-sub">
                {metrics.failed === 0
                  ? "Zero users saw an error"
                  : `${formatPct(metrics.failureRate)} hit reset / timeout / 5xx`}
              </div>
            </article>
            <article className="kpi-card">
              <div className="kpi-label">Unknown Outcome (Unobserved)</div>
              <div className="kpi-value">{metrics.unobserved}</div>
              <div className="kpi-sub">Never assumed safe or failed</div>
            </article>
            <article className="kpi-card">
              <div className="kpi-label">Rollout Speed (60 s Limit)</div>
              <div className="kpi-value">
                {clocks.guardrailDurationMs !== null ? formatMs(clocks.guardrailDurationMs) : "N/A"}
              </div>
              <div className="kpi-sub">
                {clocks.guardrailOver60s === null
                  ? "No rollout timer recorded"
                  : clocks.guardrailOver60s
                    ? "OVER 60 s guardrail limit"
                    : "PASS · within 60 s safety limit"}
              </div>
            </article>
          </section>

          {/* 3. Visual Timeline Strip (See When Requests Ran vs Pod Shutdown) */}
          <section className="nb-card" aria-labelledby="visual-timeline-heading">
            <div className="nb-card-head">
              <div>
                <h2 id="visual-timeline-heading" className="nb-card-title">
                  Visual Timeline: Requests vs Pod Shutdown
                </h2>
                <p className="nb-card-sub">
                  Green bars finished safely · Red bars dropped during shutdown · Yellow bars have
                  unknown timing
                </p>
              </div>
              <span className="nb-badge">Total Span: {formatMs(metrics.maxTimelineMs)}</span>
            </div>

            <div className="timeline-viz">
              {record.rollout && (
                <div className="timeline-row">
                  <span className="timeline-label">ROLLOUT</span>
                  <div className="timeline-bar-track">
                    {clocks.patchAckMs !== null && clocks.guardrailCompleteMs !== null && (
                      <div
                        className="timeline-bar-fill bar-rollout"
                        style={{
                          insetInlineStart: `${(clocks.patchAckMs / metrics.maxTimelineMs) * 100}%`,
                          inlineSize: `${Math.max(
                            3,
                            ((clocks.guardrailCompleteMs - clocks.patchAckMs) /
                              metrics.maxTimelineMs) *
                              100,
                          )}%`,
                        }}
                      />
                    )}
                  </div>
                  <span className="timeline-meta">
                    {formatMs(clocks.patchAckMs)} &rarr; {formatMs(clocks.guardrailCompleteMs)}
                  </span>
                </div>
              )}

              {record.requests.slice(0, 24).map((req) => {
                const start = req.sent_offset_ms ?? req.offered_offset_ms;
                const end = req.finished_offset_ms ?? start;
                const dur = requestDurationMs(req);
                const leftPct = Math.min(98, (start / metrics.maxTimelineMs) * 100);
                const widthPct =
                  req.outcome === "unobserved"
                    ? 4
                    : Math.max(2, ((Math.max(end, start) - start) / metrics.maxTimelineMs) * 100);
                const barClass =
                  req.outcome === "completed"
                    ? "bar-completed"
                    : req.outcome === "failed"
                      ? "bar-failed"
                      : "bar-unobserved";

                return (
                  <div className="timeline-row" key={req.request_id}>
                    <span className="timeline-label">{req.request_id}</span>
                    <div className="timeline-bar-track">
                      <div
                        className={`timeline-bar-fill ${barClass}`}
                        style={{
                          insetInlineStart: `${leftPct}%`,
                          inlineSize: `${Math.min(100 - leftPct, widthPct)}%`,
                        }}
                      />
                    </div>
                    <span className="timeline-meta">
                      {req.outcome === "completed"
                        ? `SAVED (${formatMs(dur)})`
                        : req.outcome === "failed"
                          ? `DROPPED (${req.error_kind ?? req.http_status ?? "err"})`
                          : "UNKNOWN"}
                    </span>
                  </div>
                );
              })}
            </div>
          </section>

          {/* 4. Progressive Disclosures for Deep Engineering Details */}
          <details className="nb-disclosure">
            <summary>
              Detailed Request Table ({record.requests.length} requests — filter by saved / dropped)
            </summary>
            <div className="nb-disclosure-body">
              <div className="filter-bar">
                {(["all", "completed", "failed", "unobserved"] as OutcomeFilter[]).map((f) => (
                  <button
                    key={f}
                    type="button"
                    className={`nb-btn ${outcomeFilter === f ? "nb-btn-primary" : ""}`}
                    aria-pressed={outcomeFilter === f}
                    onClick={() => setOutcomeFilter(f)}
                  >
                    {f === "all"
                      ? `All (${metrics.scheduled})`
                      : f === "completed"
                        ? `Saved (${metrics.completed})`
                        : f === "failed"
                          ? `Dropped (${metrics.failed})`
                          : `Unknown (${metrics.unobserved})`}
                  </button>
                ))}
                <label className="visually-hidden" htmlFor="req-search">
                  Filter requests
                </label>
                <input
                  id="req-search"
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search ID / error / pod..."
                  className="nb-btn"
                  style={{ minInlineSize: "190px", textTransform: "none" }}
                />
              </div>

              <div className="table-wrapper" tabIndex={0} role="region" aria-label="Per-request log">
                <table className="nb-table">
                  <thead>
                    <tr>
                      <th scope="col">Request ID</th>
                      <th scope="col">Outcome</th>
                      <th scope="col">HTTP</th>
                      <th scope="col">Error</th>
                      <th scope="col" className="num">
                        Sent (ms)
                      </th>
                      <th scope="col" className="num">
                        Finished (ms)
                      </th>
                      <th scope="col" className="num">
                        Duration
                      </th>
                      <th scope="col">Pod UID</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredRequests.map((req) => (
                      <tr key={req.request_id}>
                        <td style={colLabel("Request ID")}>
                          <code className="nb-code-inline">{req.request_id}</code>
                        </td>
                        <td style={colLabel("Outcome")}>
                          <span
                            className={`nb-badge ${
                              req.outcome === "completed"
                                ? "nb-badge-ok"
                                : req.outcome === "failed"
                                  ? "nb-badge-fail"
                                  : "nb-badge-warn"
                            }`}
                          >
                            {req.outcome === "completed"
                              ? "SAVED"
                              : req.outcome === "failed"
                                ? "DROPPED"
                                : "UNKNOWN"}
                          </span>
                        </td>
                        <td style={colLabel("HTTP")}>{req.http_status ?? "—"}</td>
                        <td style={colLabel("Error")}>{req.error_kind ?? "—"}</td>
                        <td className="num" style={colLabel("Sent (ms)")}>
                          {req.sent_offset_ms ?? "—"}
                        </td>
                        <td className="num" style={colLabel("Finished (ms)")}>
                          {req.finished_offset_ms ?? "—"}
                        </td>
                        <td className="num" style={colLabel("Duration")}>
                          {formatMs(requestDurationMs(req))}
                        </td>
                        <td style={colLabel("Pod UID")}>
                          {req.pod_uid ? (
                            <code className="nb-code-inline">{req.pod_uid}</code>
                          ) : (
                            "—"
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </details>

          <details className="nb-disclosure">
            <summary>
              Technical Clocks, Mode Match &amp; Frozen HTTP/1.1 Settings (Latency p50:{" "}
              {formatMs(metrics.latency.medianMs)} · p95: {formatMs(metrics.latency.p95Ms)})
            </summary>
            <div className="nb-disclosure-body">
              <div className="two-col">
                <div className="nb-card" style={{ boxShadow: "none" }}>
                  <h3 className="nb-card-title">Assignment &amp; Applied Mode</h3>
                  <dl className="kv-list">
                    <dt>Identity</dt>
                    <dd>{record.assignment.identity}</dd>
                    <dt>Assigned Mode</dt>
                    <dd>{record.assignment.assigned_mode}</dd>
                    <dt>Applied Mode(s)</dt>
                    <dd>
                      {metrics.appliedModes.length > 0
                        ? metrics.appliedModes.join(", ")
                        : "none logged"}
                    </dd>
                    <dt>Mode Match</dt>
                    <dd>
                      {metrics.modeMatchesAssigned === true
                        ? "MATCH"
                        : metrics.modeMatchesAssigned === false
                          ? "MISMATCH"
                          : "N/A"}
                    </dd>
                    <dt>Seed</dt>
                    <dd>{record.seed}</dd>
                    <dt>Exclusions</dt>
                    <dd>{record.exclusions.length > 0 ? record.exclusions.join(", ") : "none"}</dd>
                  </dl>
                </div>

                <div className="nb-card" style={{ boxShadow: "none" }}>
                  <h3 className="nb-card-title">Dual Rollout Clocks &amp; HTTP/1.1 Settings</h3>
                  <dl className="kv-list">
                    <dt>Patch Ack</dt>
                    <dd>{formatMs(clocks.patchAckMs)}</dd>
                    <dt>Deployment Complete</dt>
                    <dd>{formatMs(clocks.deploymentDurationMs)}</dd>
                    <dt>Guardrail Complete</dt>
                    <dd>{formatMs(clocks.guardrailDurationMs)}</dd>
                    <dt>HTTP Version</dt>
                    <dd>HTTP/{record.client_settings.http_version}</dd>
                    <dt>Concurrency / Max Conns</dt>
                    <dd>
                      {record.client_settings.concurrency} /{" "}
                      {record.client_settings.max_connections}
                    </dd>
                    <dt>Keep-Alive / Timeout</dt>
                    <dd>
                      {record.client_settings.max_keepalive_connections} /{" "}
                      {formatMs(record.client_settings.timeout_ms)}
                    </dd>
                  </dl>
                </div>
              </div>
            </div>
          </details>

          <details className="nb-disclosure">
            <summary>
              Pod Lifecycle &amp; Chronological Event Log ({timeline.length} total events)
            </summary>
            <div className="nb-disclosure-body">
              <div className="table-wrapper" tabIndex={0} role="region" aria-label="Merged timeline">
                <table className="nb-table">
                  <thead>
                    <tr>
                      <th scope="col" className="num">
                        Time
                      </th>
                      <th scope="col">Type</th>
                      <th scope="col">Event Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {timeline.map((ev) => (
                      <tr key={ev.id}>
                        <td className="num" style={colLabel("Time")}>
                          {ev.offsetMs === null ? "unobserved" : `${ev.offsetMs} ms`}
                        </td>
                        <td style={colLabel("Type")}>
                          <span className={`nb-badge nb-badge-${ev.tone}`}>{ev.badge}</span>
                        </td>
                        <td style={colLabel("Event Detail")}>{ev.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </details>

          <details className="nb-disclosure">
            <summary>Raw RunRecord v1 JSON (Schema v{record.schema_version})</summary>
            <div className="nb-disclosure-body">
              <div className="nb-action-row">
                <button type="button" className="nb-btn" onClick={handleDownloadJson}>
                  Download JSON File
                </button>
              </div>
              <pre className="nb-pre">{JSON.stringify(record, null, 2)}</pre>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
