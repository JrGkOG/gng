import { useEffect, useMemo, useState } from "react";
import type { CSSProperties } from "react";
import {
  MODE_GUIDE,
  buildTimeline,
  computeRolloutClocks,
  computeRunMetrics,
  describeRunVerdict,
  formatModeName,
  formatModeShortName,
  formatMs,
  formatPct,
  formatProfileName,
  requestDurationMs,
  type Fetched,
  type RequestEvent,
  type RunRecord,
  type RunSummary,
  type ShutdownModeName,
} from "../api";

interface RunDetailPanelProps {
  runs: RunSummary[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  runDetail: Fetched<RunRecord> | null;
  onBackToList: () => void;
  onOpenResults?: () => void;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

type OutcomeFilter = "all" | "completed" | "failed" | "unobserved";

export default function RunDetailPanel({
  runs,
  selectedRunId,
  onSelectRun,
  runDetail,
  onBackToList,
  onOpenResults,
}: RunDetailPanelProps) {
  const [matrixFilter, setMatrixFilter] = useState<OutcomeFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedReqId, setSelectedReqId] = useState<string | null>(null);

  const record = runDetail?.ok ? runDetail.data : null;
  const metrics = useMemo(() => (record ? computeRunMetrics(record) : null), [record]);
  const clocks = useMemo(
    () => (record ? computeRolloutClocks(record.rollout) : null),
    [record],
  );
  const verdict = useMemo(() => (record ? describeRunVerdict(record) : null), [record]);
  const timeline = useMemo(() => (record ? buildTimeline(record) : []), [record]);

  useEffect(() => {
    if (!record || record.requests.length === 0) {
      setSelectedReqId(null);
      return;
    }
    const firstDrop = record.requests.find((r) => r.outcome === "failed");
    setSelectedReqId(firstDrop?.request_id ?? record.requests[0].request_id);
    setMatrixFilter("all");
  }, [record?.run_id]);

  const inspectedRequest: RequestEvent | null = useMemo(() => {
    if (!record || !selectedReqId) return null;
    return record.requests.find((r) => r.request_id === selectedReqId) ?? null;
  }, [record, selectedReqId]);

  const filteredRequests = useMemo(() => {
    if (!record) return [];
    const q = searchQuery.trim().toLowerCase();
    return record.requests.filter((r) => {
      if (matrixFilter !== "all" && r.outcome !== matrixFilter) return false;
      if (!q) return true;
      return (
        r.request_id.toLowerCase().includes(q) ||
        (r.error_kind ?? "").toLowerCase().includes(q) ||
        (r.pod_uid ?? "").toLowerCase().includes(q) ||
        String(r.http_status ?? "").includes(q)
      );
    });
  }, [record, matrixFilter, searchQuery]);

  const podSummary = useMemo(() => {
    if (!record) return { oldPods: [] as string[], otherPods: [] as string[] };
    const oldSet = new Set(record.rollout?.old_pod_uids ?? []);
    const allPods = new Set<string>(oldSet);
    record.pod_events.forEach((e) => allPods.add(e.pod_uid));
    record.requests.forEach((r) => {
      if (r.pod_uid) allPods.add(r.pod_uid);
    });
    return {
      oldPods: Array.from(oldSet),
      otherPods: Array.from(allPods).filter((uid) => !oldSet.has(uid)),
    };
  }, [record]);

  const dominantError = useMemo(() => {
    if (!metrics) return null;
    const entries = Object.entries(metrics.errorKinds).sort((a, b) => b[1] - a[1]);
    return entries[0] ? `${entries[0][0]} (${entries[0][1]})` : null;
  }, [metrics]);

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

  const modeInfo =
    record && record.assignment.assigned_mode in MODE_GUIDE
      ? MODE_GUIDE[record.assignment.assigned_mode as ShutdownModeName]
      : null;

  return (
    <div className="ot-view">
      {/* Page Header & Breadcrumb Context Strip */}
      <div className="ot-page-header">
        <div className="ot-page-header-left">
          <nav className="ot-breadcrumbs" aria-label="Breadcrumbs">
            <ol>
              <li>
                <a
                  href="#runs"
                  onClick={(e) => {
                    e.preventDefault();
                    onBackToList();
                  }}
                >
                  Runs
                </a>
              </li>
              <li>
                <a href="#detail" aria-current="page" onClick={(e) => e.preventDefault()}>
                  {selectedRunId ?? "No Run Selected"}
                </a>
              </li>
            </ol>
          </nav>

          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "10px" }}>
            <h1 className="ot-page-title">Run Lifecycle</h1>
            {record && (
              <>
                <span className={`ot-badge ${record.synthetic ? "ot-badge-warn" : "ot-badge-ok"}`}>
                  {record.synthetic ? "SYNTHETIC FIXTURE" : "MEASURED"}
                </span>
                <span className="ot-badge ot-badge-sky">
                  {formatModeName(record.assignment.assigned_mode)}
                </span>
                <span className="ot-badge">{formatProfileName(record.profile)}</span>
              </>
            )}
            {metrics && (
              <span
                className={`ot-badge ${
                  metrics.failed > 0
                    ? "ot-badge-fail"
                    : metrics.unobserved > 0
                      ? "ot-badge-warn"
                      : "ot-badge-ok"
                }`}
              >
                <span
                  className={`ot-status-pip ${
                    metrics.failed > 0 ? "is-fail" : metrics.unobserved > 0 ? "is-warn" : ""
                  }`}
                  aria-hidden="true"
                />
                {metrics.failed > 0
                  ? `${metrics.failed} Dropped`
                  : metrics.unobserved > 0
                    ? `${metrics.unobserved} Unobserved`
                    : "0 Dropped"}
              </span>
            )}
          </div>
        </div>

        <div className="ot-page-actions">
          <label className="visually-hidden" htmlFor="detail-run-switcher">
            Select run
          </label>
          <select
            id="detail-run-switcher"
            className="ot-select"
            value={selectedRunId ?? ""}
            onChange={(e) => onSelectRun(e.target.value)}
            disabled={runs.length === 0}
            style={{ maxInlineSize: "260px" }}
          >
            {runs.length === 0 ? (
              <option value="">No runs loaded</option>
            ) : (
              runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({formatModeShortName(r.assigned_mode)})
                </option>
              ))
            )}
          </select>
          <button type="button" className="ot-btn" onClick={onBackToList}>
            All Runs
          </button>
          {onOpenResults && (
            <button type="button" className="ot-btn" onClick={onOpenResults}>
              Benchmarks
            </button>
          )}
          {record && (
            <button type="button" className="ot-btn ot-btn-primary" onClick={handleDownloadJson}>
              Export JSON
            </button>
          )}
        </div>
      </div>

      {!selectedRunId && (
        <section className="ot-card">
          <p className="ot-hint">
            No run selected. Choose a run from <strong>Rollout Runs</strong> to inspect its measured
            pod cutover timeline and per-request trace.
          </p>
        </section>
      )}

      {selectedRunId && !runDetail && (
        <section className="ot-card">
          <p className="ot-hint">Loading RunRecord v1 for {selectedRunId}...</p>
        </section>
      )}

      {runDetail && !runDetail.ok && (
        <div className="ot-banner tone-fail" role="alert">
          <span>
            Could not load <code className="ot-code-inline">{selectedRunId}</code>:{" "}
            {runDetail.error}
          </span>
        </div>
      )}

      {record && metrics && clocks && verdict && (
        <>
          {/* Evidence Honesty & Error Notices */}
          {record.synthetic && (
            <div className="ot-banner tone-warn" role="note">
              <span>
                <strong>Synthetic fixture · not a measured run</strong> — example contract data,
                not a measured <code className="ot-code-inline">kind</code> rollout. Run{" "}
                <code className="ot-code-inline">make demo-offline</code> to record measured runs.
              </span>
            </div>
          )}

          {record.errors.length > 0 && (
            <div className="ot-banner tone-fail" role="alert">
              <span>
                <strong>Run errors:</strong> {record.errors.join("; ")}
              </span>
            </div>
          )}

          {record.exclusions.length > 0 && (
            <div className="ot-banner tone-info" role="note">
              <span>
                <strong>Scoring exclusions:</strong>{" "}
                <span className="mono">{record.exclusions.join(" · ")}</span>
              </span>
            </div>
          )}

          {/* 6-Up Metric Strip */}
          <section className="ot-kpi-grid-6" aria-label="Run lifecycle telemetry">
            <article className="ot-kpi-card">
              <span className="ot-label-upper">Total Injected</span>
              <div className="ot-kpi-figure-row">
                <span className="ot-kpi-figure">{metrics.scheduled}</span>
                <span className="ot-kpi-unit">req</span>
              </div>
              <div className="ot-kpi-foot">
                <span>HTTP/{record.client_settings?.http_version ?? "1.1"}</span>
                <span>
                  {record.client_settings ? `c=${record.client_settings.concurrency}` : `seed ${record.seed}`}
                </span>
              </div>
            </article>

            <article className="ot-kpi-card">
              <span className="ot-label-upper">Completed Clean</span>
              <div className="ot-kpi-figure-row">
                <span className="ot-kpi-figure tone-ok">{metrics.completed}</span>
                <span className="ot-kpi-unit" style={{ color: "var(--emerald)" }}>
                  {formatPct(metrics.completionRate)}
                </span>
              </div>
              <div className="ot-kpi-foot">
                <span>HTTP 200</span>
                <span>p50 {formatMs(metrics.latency.medianMs)}</span>
              </div>
            </article>

            <article className="ot-kpi-card">
              <span className="ot-label-upper">Dropped Requests</span>
              <div className="ot-kpi-figure-row">
                <span className={`ot-kpi-figure ${metrics.failed > 0 ? "tone-fail" : ""}`}>
                  {metrics.failed}
                </span>
                <span className="ot-kpi-unit">{formatPct(metrics.failureRate)}</span>
              </div>
              <div className="ot-kpi-foot">
                <span>{dominantError ?? "zero resets"}</span>
              </div>
            </article>

            <article className="ot-kpi-card">
              <span className="ot-label-upper">Unobserved</span>
              <div className="ot-kpi-figure-row">
                <span className={`ot-kpi-figure ${metrics.unobserved > 0 ? "tone-warn" : ""}`}>
                  {metrics.unobserved}
                </span>
                <span className="ot-kpi-unit">unknown</span>
              </div>
              <div className="ot-kpi-foot">
                <span>never assumed ok</span>
              </div>
            </article>

            <article className="ot-kpi-card">
              <span className="ot-label-upper">Guardrail Time</span>
              <div className="ot-kpi-figure-row">
                <span
                  className={`ot-kpi-figure ${
                    clocks.guardrailOver60s === true ? "tone-fail" : ""
                  }`}
                  style={{ fontSize: "20px" }}
                >
                  {clocks.guardrailDurationMs !== null ? formatMs(clocks.guardrailDurationMs) : "N/A"}
                </span>
              </div>
              <div className="ot-kpi-foot">
                <span>
                  {clocks.guardrailOver60s === null
                    ? "unrecorded"
                    : clocks.guardrailOver60s
                      ? "over 60s limit"
                      : "within 60s SLA"}
                </span>
              </div>
            </article>

            <article className="ot-kpi-card">
              <span className="ot-label-upper">Mode Verification</span>
              <div className="ot-kpi-figure-row">
                <span
                  className={`ot-kpi-figure ${
                    metrics.modeMatchesAssigned === true
                      ? "tone-ok"
                      : metrics.modeMatchesAssigned === false
                        ? "tone-fail"
                        : ""
                  }`}
                  style={{ fontSize: "20px" }}
                >
                  {metrics.modeMatchesAssigned === true
                    ? "Match"
                    : metrics.modeMatchesAssigned === false
                      ? "Mismatch"
                      : "N/A"}
                </span>
              </div>
              <div className="ot-kpi-foot">
                <span>
                  {metrics.appliedModes.length > 0
                    ? metrics.appliedModes.map(formatModeShortName).join(", ")
                    : "no pod log"}
                </span>
              </div>
            </article>
          </section>

          {/* Old vs Replacement ReplicaTarget Bar */}
          <section className="ot-replica-bar" aria-label="Pod cutover targets">
            <div className="ot-replica-box">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                <span className="ot-label-upper">Old ReplicaTarget</span>
                <span className="ot-badge ot-badge-warn">Terminating</span>
              </div>
              {podSummary.oldPods.length === 0 ? (
                <span className="ot-hint">No terminating pod UIDs recorded in rollout metadata.</span>
              ) : (
                podSummary.oldPods.map((uid) => {
                  const reqCount = record.requests.filter((r) => r.pod_uid === uid).length;
                  const evs = record.pod_events.filter((e) => e.pod_uid === uid);
                  return (
                    <div key={uid} style={{ display: "grid", gap: "3px" }}>
                      <code className="ot-code-inline" style={{ justifySelf: "start" }}>
                        {uid}
                      </code>
                      <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                        {reqCount} reqs ·{" "}
                        {evs.length > 0
                          ? evs.map((e) => `${e.kind}@${e.offset_ms}ms`).join(" → ")
                          : "no pod events"}
                      </span>
                    </div>
                  );
                })
              )}
            </div>

            <div className="ot-cutover-pill">
              <div>CUTOVER</div>
              <div style={{ color: "var(--text-primary)", marginBlockStart: "2px" }}>
                {clocks.deploymentDurationMs !== null
                  ? formatMs(clocks.deploymentDurationMs)
                  : "unrecorded"}
              </div>
            </div>

            <div className="ot-replica-box">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                <span className="ot-label-upper">Replacement ReplicaTarget</span>
                <span className="ot-badge ot-badge-ok">Serving</span>
              </div>
              {podSummary.otherPods.length === 0 ? (
                <span className="ot-hint">No replacement pod events recorded for this run.</span>
              ) : (
                podSummary.otherPods.map((uid) => {
                  const reqCount = record.requests.filter((r) => r.pod_uid === uid).length;
                  const evs = record.pod_events.filter((e) => e.pod_uid === uid);
                  return (
                    <div key={uid} style={{ display: "grid", gap: "3px" }}>
                      <code className="ot-code-inline" style={{ justifySelf: "start" }}>
                        {uid}
                      </code>
                      <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                        {reqCount} reqs ·{" "}
                        {evs.length > 0
                          ? evs.map((e) => `${e.kind}@${e.offset_ms}ms`).join(" → ")
                          : "ready"}
                      </span>
                    </div>
                  );
                })
              )}
            </div>
          </section>

          {/* Lifecycle & Request Timeline Card */}
          <section className="ot-card" aria-labelledby="timeline-heading">
            <div className="ot-card-head">
              <div>
                <h2 id="timeline-heading" className="ot-card-title">
                  Lifecycle &amp; Request Timeline
                </h2>
                <p className="ot-card-sub">
                  {verdict.headline} — {verdict.detail}
                </p>
              </div>
              <span className="ot-badge">Span {formatMs(metrics.maxTimelineMs)}</span>
            </div>

            <div className="ot-timeline-lanes">
              {record.rollout && (
                <div className="ot-timeline-row">
                  <span className="ot-timeline-label" style={{ color: "var(--sky)" }}>
                    Rollout Window
                  </span>
                  <div className="ot-timeline-track">
                    {clocks.patchAckMs !== null && clocks.guardrailCompleteMs !== null && (
                      <div
                        className="ot-timeline-bar is-rollout"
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
                  <span className="ot-timeline-meta">
                    {formatMs(clocks.patchAckMs)} &rarr; {formatMs(clocks.guardrailCompleteMs)}
                  </span>
                </div>
              )}

              {record.requests.slice(0, 20).map((req) => {
                const start = req.sent_offset_ms ?? req.offered_offset_ms;
                const end = req.finished_offset_ms ?? start;
                const dur = requestDurationMs(req);
                const leftPct = Math.min(98, (start / metrics.maxTimelineMs) * 100);
                const widthPct =
                  req.outcome === "unobserved"
                    ? 4
                    : Math.max(2, ((Math.max(end, start) - start) / metrics.maxTimelineMs) * 100);
                const cls =
                  req.outcome === "completed"
                    ? "is-ok"
                    : req.outcome === "failed"
                      ? "is-fail"
                      : "is-warn";

                return (
                  <div className="ot-timeline-row" key={req.request_id}>
                    <span className="ot-timeline-label">{req.request_id}</span>
                    <div className="ot-timeline-track">
                      <div
                        className={`ot-timeline-bar ${cls}`}
                        style={{
                          insetInlineStart: `${leftPct}%`,
                          inlineSize: `${Math.min(100 - leftPct, widthPct)}%`,
                        }}
                      />
                    </div>
                    <span className="ot-timeline-meta">
                      {req.outcome === "completed"
                        ? `200 (${formatMs(dur)})`
                        : req.outcome === "failed"
                          ? `${req.error_kind ?? req.http_status ?? "failed"}`
                          : "unobserved"}
                    </span>
                  </div>
                );
              })}
              {record.requests.length > 20 && (
                <p className="ot-hint" style={{ fontSize: "11.5px", paddingBlockStart: "4px" }}>
                  Showing first 20 of {record.requests.length} requests in timeline lanes — inspect
                  all {record.requests.length} in the Cutover Request Matrix and Full Table below.
                </p>
              )}
            </div>
          </section>

          {/* Cutover Request Matrix */}
          <section className="ot-card" aria-labelledby="matrix-heading">
            <div className="ot-card-head">
              <div>
                <h2 id="matrix-heading" className="ot-card-title">
                  Cutover Request Matrix
                </h2>
                <p className="ot-card-sub">
                  Select any request cell to inspect its exact timestamps, pod target, and failure
                  context below.
                </p>
              </div>

              <div className="ot-segmented" role="group" aria-label="Filter request matrix">
                {(["all", "completed", "failed", "unobserved"] as OutcomeFilter[]).map((f) => (
                  <button
                    key={f}
                    type="button"
                    className="ot-seg-btn"
                    aria-pressed={matrixFilter === f}
                    onClick={() => setMatrixFilter(f)}
                  >
                    {f === "all"
                      ? `All (${metrics.scheduled})`
                      : f === "completed"
                        ? `OK (${metrics.completed})`
                        : f === "failed"
                          ? `Errors (${metrics.failed})`
                          : `Unobs (${metrics.unobserved})`}
                  </button>
                ))}
              </div>
            </div>

            {filteredRequests.length === 0 ? (
              <p className="ot-hint">No requests match this outcome filter.</p>
            ) : (
              <div className="ot-matrix-grid" role="group" aria-label="Request outcome cells">
                {filteredRequests.map((req) => {
                  const tone =
                    req.outcome === "completed"
                      ? "ok"
                      : req.outcome === "failed"
                        ? "fail"
                        : "warn";
                  const glyph =
                    req.outcome === "completed"
                      ? `✓ ${req.http_status ?? 200}`
                      : req.outcome === "failed"
                        ? `✕ ${req.http_status ?? "RST"}`
                        : "? UNOBS";
                  return (
                    <button
                      key={req.request_id}
                      type="button"
                      className={`ot-matrix-cell tone-${tone}`}
                      aria-pressed={selectedReqId === req.request_id}
                      onClick={() => setSelectedReqId(req.request_id)}
                    >
                      <span>{glyph}</span>
                      <span className="ot-matrix-sub">{req.request_id}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          {/* Bottom Split: Request Inspector (Left) + Event Trace Stream (Right) */}
          <div className="ot-two-col">
            <section className="ot-card" aria-labelledby="inspector-heading">
              <div className="ot-card-head">
                <h2 id="inspector-heading" className="ot-card-title">
                  Request Inspector
                </h2>
                {inspectedRequest && (
                  <span
                    className={`ot-badge ${
                      inspectedRequest.outcome === "completed"
                        ? "ot-badge-ok"
                        : inspectedRequest.outcome === "failed"
                          ? "ot-badge-fail"
                          : "ot-badge-warn"
                    }`}
                  >
                    {inspectedRequest.outcome.toUpperCase()}
                  </span>
                )}
              </div>

              {inspectedRequest ? (
                <>
                  <dl className="ot-kv-list">
                    <dt>Request ID</dt>
                    <dd>{inspectedRequest.request_id}</dd>
                    <dt>HTTP Status</dt>
                    <dd>{inspectedRequest.http_status ?? "none observed"}</dd>
                    <dt>Error Kind</dt>
                    <dd>{inspectedRequest.error_kind ?? "none"}</dd>
                    <dt>Offered / Planned</dt>
                    <dd>
                      +{inspectedRequest.offered_offset_ms}ms (planned{" "}
                      {inspectedRequest.planned_duration_ms}ms)
                    </dd>
                    <dt>Sent &rarr; Finished</dt>
                    <dd>
                      {inspectedRequest.sent_offset_ms ?? "unobserved"}ms &rarr;{" "}
                      {inspectedRequest.finished_offset_ms ?? "unobserved"}ms (
                      {formatMs(requestDurationMs(inspectedRequest))})
                    </dd>
                    <dt>Served By Pod</dt>
                    <dd>{inspectedRequest.pod_uid ?? "unobserved"}</dd>
                  </dl>
                  {modeInfo && (
                    <div className="ot-banner" style={{ fontSize: "12px" }}>
                      <span>
                        <strong>Strategy ({modeInfo.label}):</strong> {modeInfo.plainEnglish}
                      </span>
                    </div>
                  )}
                </>
              ) : (
                <p className="ot-hint">Select any request tile above to inspect it.</p>
              )}
            </section>

            <section className="ot-card" aria-labelledby="trace-stream-heading">
              <div className="ot-card-head">
                <h2 id="trace-stream-heading" className="ot-card-title">
                  Pod &amp; Request Trace Stream
                </h2>
                <span className="ot-badge">{timeline.length} events</span>
              </div>

              <div className="ot-trace-stream" tabIndex={0} role="region" aria-label="Event trace">
                {timeline.map((ev) => (
                  <div className="ot-trace-line" key={ev.id}>
                    <span style={{ color: "var(--text-muted)" }}>
                      {ev.offsetMs === null ? "not observed" : `T+${ev.offsetMs}ms`}
                    </span>
                    <span
                      style={{
                        color:
                          ev.tone === "ok"
                            ? "var(--emerald)"
                            : ev.tone === "fail"
                              ? "var(--rose)"
                              : ev.tone === "warn"
                                ? "var(--amber)"
                                : "var(--sky)",
                      }}
                    >
                      [{ev.badge}]
                    </span>
                    <span style={{ color: "var(--text-primary)", overflowWrap: "anywhere" }}>
                      {ev.detail}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          </div>

          {/* Collapsible Deep Tables & Raw JSON */}
          <details className="ot-disclosure">
            <summary>
              Full Per-Request Table ({record.requests.length} rows) &amp; Search
            </summary>
            <div className="ot-disclosure-body">
              <div className="ot-page-actions">
                <label className="visually-hidden" htmlFor="req-table-search">
                  Search request table
                </label>
                <input
                  id="req-table-search"
                  type="search"
                  className="ot-input"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search ID, error kind, pod UID..."
                  style={{ inlineSize: "240px" }}
                />
              </div>

              <div className="ot-table-wrapper" tabIndex={0} role="region" aria-label="Request log">
                <table className="ot-table">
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
                          <code className="ot-code-inline">{req.request_id}</code>
                        </td>
                        <td style={colLabel("Outcome")}>
                          <span
                            className={`ot-badge ${
                              req.outcome === "completed"
                                ? "ot-badge-ok"
                                : req.outcome === "failed"
                                  ? "ot-badge-fail"
                                  : "ot-badge-warn"
                            }`}
                          >
                            {req.outcome}
                          </span>
                        </td>
                        <td className="mono" style={colLabel("HTTP")}>
                          {req.http_status ?? "—"}
                        </td>
                        <td className="mono" style={colLabel("Error")}>
                          {req.error_kind ?? "—"}
                        </td>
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
                            <code className="ot-code-inline">{req.pod_uid}</code>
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

          <details className="ot-disclosure">
            <summary>
              Dual Rollout Clocks, Latency Percentiles &amp; Evidence Metadata (p50{" "}
              {formatMs(metrics.latency.medianMs)} · p95 {formatMs(metrics.latency.p95Ms)})
            </summary>
            <div className="ot-disclosure-body">
              <div className="ot-two-col">
                <dl className="ot-kv-list">
                  <dt>Identity</dt>
                  <dd>{record.assignment.identity}</dd>
                  <dt>Assigned Mode</dt>
                  <dd>{record.assignment.assigned_mode}</dd>
                  <dt>Applied Mode(s)</dt>
                  <dd>
                    {metrics.appliedModes.length > 0 ? metrics.appliedModes.join(", ") : "none"}
                  </dd>
                  <dt>Seed</dt>
                  <dd>{record.seed}</dd>
                  <dt>Exclusions</dt>
                  <dd>{record.exclusions.length > 0 ? record.exclusions.join(", ") : "none"}</dd>
                  <dt>Artifacts</dt>
                  <dd>{record.artifacts.length > 0 ? record.artifacts.join(", ") : "none"}</dd>
                </dl>

                <dl className="ot-kv-list">
                  <dt>Patch Ack</dt>
                  <dd>{formatMs(clocks.patchAckMs)}</dd>
                  <dt>Deployment Complete</dt>
                  <dd>{formatMs(clocks.deploymentDurationMs)}</dd>
                  <dt>Guardrail Complete</dt>
                  <dd>{formatMs(clocks.guardrailDurationMs)}</dd>
                  {record.client_settings && (
                    <>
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
                    </>
                  )}
                </dl>
              </div>
            </div>
          </details>

          <details className="ot-disclosure">
            <summary>Raw RunRecord v1 JSON (Schema v{record.schema_version})</summary>
            <div className="ot-disclosure-body">
              <pre className="ot-terminal">{JSON.stringify(record, null, 2)}</pre>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
