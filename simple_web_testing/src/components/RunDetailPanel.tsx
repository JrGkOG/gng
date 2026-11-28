import { useEffect, useMemo, useState } from "react";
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
  type RequestEvent,
  type RunRecord,
  type ShutdownModeName,
} from "../api";
import type { CombinedRunItem } from "./RunsListPanel";

interface RunDetailPanelProps {
  runs: CombinedRunItem[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  runDetail: Fetched<RunRecord> | null;
  onBackToList: () => void;
  onOpenSwitches: () => void;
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
  onOpenSwitches,
}: RunDetailPanelProps) {
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeFilter>("all");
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
  }, [record?.run_id]);

  const inspectedRequest: RequestEvent | null = useMemo(() => {
    if (!record || !selectedReqId) return null;
    return record.requests.find((r) => r.request_id === selectedReqId) ?? null;
  }, [record, selectedReqId]);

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

  const podSummary = useMemo(() => {
    if (!record) return { oldPods: [] as string[], otherPods: [] as string[] };
    const oldSet = new Set(record.rollout?.old_pod_uids ?? []);
    const allPods = new Set<string>(oldSet);
    record.pod_events.forEach((e) => allPods.add(e.pod_uid));
    record.requests.forEach((r) => {
      if (r.pod_uid) allPods.add(r.pod_uid);
    });
    const oldPods = Array.from(oldSet);
    const otherPods = Array.from(allPods).filter((uid) => !oldSet.has(uid));
    return { oldPods, otherPods };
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

  const selectedOrigin = runs.find((r) => r.run_id === selectedRunId)?.origin;
  const modeInfo =
    record && record.assignment.assigned_mode in MODE_GUIDE
      ? MODE_GUIDE[record.assignment.assigned_mode as ShutdownModeName]
      : null;

  return (
    <div className="ot-panel-stack">
      {/* Sticky Context & Run Selector Strip */}
      <div className="ot-context-bar" role="region" aria-label="Selected run context">
        <div className="ot-breadcrumb">
          <button type="button" className="ot-btn" onClick={onBackToList}>
            &larr; RUNS
          </button>
          <span style={{ color: "var(--text-muted)" }}>/</span>
          <label className="visually-hidden" htmlFor="detail-run-switcher">
            Select rollout run
          </label>
          <select
            id="detail-run-switcher"
            className="ot-select"
            value={selectedRunId ?? ""}
            onChange={(e) => onSelectRun(e.target.value)}
            disabled={runs.length === 0}
          >
            {runs.length === 0 ? (
              <option value="">No runs loaded</option>
            ) : (
              runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({r.assigned_mode} · {r.requests_failed} dropped)
                </option>
              ))
            )}
          </select>
          {record && (
            <>
              <span className="ot-badge ot-badge-cyan">{record.assignment.assigned_mode}</span>
              <span className="ot-badge">{record.profile}</span>
            </>
          )}
        </div>

        <div className="ot-filter-group">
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
              {metrics.failed > 0
                ? `${metrics.failed} DROPPED`
                : metrics.unobserved > 0
                  ? `${metrics.unobserved} UNOBSERVED`
                  : "0 DROPPED"}
            </span>
          )}
          <button type="button" className="ot-btn" onClick={onOpenSwitches}>
            Switch Flags
          </button>
          {record && (
            <button
              type="button"
              className="ot-btn ot-btn-primary"
              onClick={handleDownloadJson}
            >
              Export JSON
            </button>
          )}
        </div>
      </div>

      {!selectedRunId && (
        <section className="ot-card">
          <p className="ot-hint">
            No run selected yet. Trigger a live local rollout in <strong>Feature Switches</strong> or
            pick a run from <strong>Runs List</strong>.
          </p>
        </section>
      )}

      {selectedRunId && !runDetail && (
        <section className="ot-card">
          <p className="ot-hint">Loading RunRecord v1 for {selectedRunId}...</p>
        </section>
      )}

      {runDetail && !runDetail.ok && (
        <div className="ot-alert tone-fail" role="alert">
          <span>
            <strong>[LOAD ERROR]</strong> Could not load{" "}
            <code className="ot-code-inline">{selectedRunId}</code>: {runDetail.error}
          </span>
        </div>
      )}

      {record && metrics && clocks && verdict && (
        <>
          {/* Truthfulness / Origin Banners */}
          {record.synthetic && selectedOrigin !== "dev_sandbox" && (
            <div className="ot-alert" role="note">
              <span>
                <strong>[SYNTHETIC FIXTURE]</strong> Example contract fixture — not a live measured
                rollout. Run a switch test or <code className="ot-code-inline">make demo-offline</code>{" "}
                for real measurements.
              </span>
            </div>
          )}

          {selectedOrigin === "dev_sandbox" && (
            <div className="ot-alert tone-info" role="note">
              <span>
                <strong>[LOCAL DEV SANDBOX · SIMULATED TRAFFIC]</strong> Executed against Area
                A&apos;s real aiohttp service with time-scaled sleeps (~1 s wall time, not a scored
                kind cluster run).
              </span>
            </div>
          )}

          {/* 6-Up Obsidian Telemetry Strip (Stitch Screen 2) */}
          <section className="ot-kpi-grid-6" aria-label="Run telemetry metrics">
            <article className="ot-kpi-card">
              <span className="ot-label-sm">TOTAL REQUESTS</span>
              <div className="ot-kpi-value-row">
                <span className="ot-kpi-value">{metrics.scheduled}</span>
              </div>
              <div className="ot-kpi-sub">
                <span>HTTP/{record.client_settings.http_version}</span>
                <span>c={record.client_settings.concurrency}</span>
              </div>
            </article>

            <article className="ot-kpi-card tone-ok">
              <span className="ot-label-sm">COMPLETED CLEAN</span>
              <div className="ot-kpi-value-row">
                <span className="ot-kpi-value">{metrics.completed}</span>
                <span className="ot-kpi-delta" style={{ color: "var(--emerald)" }}>
                  {formatPct(metrics.completionRate)}
                </span>
              </div>
              <div className="ot-kpi-sub">
                <span>HTTP 200 OK</span>
                <span>p50 {formatMs(metrics.latency.medianMs)}</span>
              </div>
            </article>

            <article className={`ot-kpi-card ${metrics.failed > 0 ? "tone-fail" : ""}`}>
              <span className="ot-label-sm">DROPPED / FAILED</span>
              <div className="ot-kpi-value-row">
                <span className="ot-kpi-value">{metrics.failed}</span>
                <span className="ot-kpi-delta">{formatPct(metrics.failureRate)}</span>
              </div>
              <div className="ot-kpi-sub">
                <span>{dominantError ?? "Zero resets / 5xx"}</span>
              </div>
            </article>

            <article className={`ot-kpi-card ${metrics.unobserved > 0 ? "tone-warn" : ""}`}>
              <span className="ot-label-sm">UNOBSERVED</span>
              <div className="ot-kpi-value-row">
                <span className="ot-kpi-value">{metrics.unobserved}</span>
              </div>
              <div className="ot-kpi-sub">
                <span>Never assumed safe</span>
              </div>
            </article>

            <article
              className={`ot-kpi-card ${
                clocks.guardrailOver60s === true
                  ? "tone-fail"
                  : clocks.guardrailOver60s === false
                    ? "tone-cyan"
                    : ""
              }`}
            >
              <span className="ot-label-sm">GUARDRAIL TIME</span>
              <div className="ot-kpi-value-row">
                <span className="ot-kpi-value" style={{ fontSize: "22px" }}>
                  {clocks.guardrailDurationMs !== null ? formatMs(clocks.guardrailDurationMs) : "N/A"}
                </span>
              </div>
              <div className="ot-kpi-sub">
                <span>
                  {clocks.guardrailOver60s === null
                    ? "Not recorded"
                    : clocks.guardrailOver60s
                      ? "OVER 60s limit"
                      : "PASS <= 60s"}
                </span>
              </div>
            </article>

            <article
              className={`ot-kpi-card ${
                metrics.modeMatchesAssigned === true
                  ? "tone-ok"
                  : metrics.modeMatchesAssigned === false
                    ? "tone-fail"
                    : ""
              }`}
            >
              <span className="ot-label-sm">MODE MATCH</span>
              <div className="ot-kpi-value-row">
                <span className="ot-kpi-value" style={{ fontSize: "22px" }}>
                  {metrics.modeMatchesAssigned === true
                    ? "MATCH"
                    : metrics.modeMatchesAssigned === false
                      ? "MISMATCH"
                      : "N/A"}
                </span>
              </div>
              <div className="ot-kpi-sub">
                <span>
                  {metrics.appliedModes.length > 0 ? metrics.appliedModes.join(", ") : "no pod log"}
                </span>
              </div>
            </article>
          </section>

          {/* Plain-English Verdict Hero */}
          <section className={`ot-verdict-banner tone-${verdict.tone}`}>
            <div>
              <p className="ot-verdict-title">{verdict.headline}</p>
              <p className="ot-verdict-detail">
                {verdict.detail}
                {modeInfo ? ` — ${modeInfo.plainEnglish}` : ""}
              </p>
            </div>
            <span className="ot-badge">
              seed {record.seed} · state {record.state}
            </span>
          </section>

          {/* Pod Orchestration Status (Old Pod vs Replacement Pods) */}
          <section className="ot-card" aria-labelledby="pod-orch-heading">
            <div className="ot-card-head">
              <div>
                <p className="ot-section-eyebrow">KUBERNETES POD LIFECYCLE EVIDENCE</p>
                <h2 id="pod-orch-heading" className="ot-card-title">
                  Pod Orchestration Status
                </h2>
              </div>
              <span className="ot-badge ot-badge-cyan">
                {record.pod_events.length} POD EVENTS RECORDED
              </span>
            </div>

            <div className="ot-pod-grid">
              <div className="ot-pod-card is-old">
                <div className="ot-mode-option-head">
                  <strong className="mono" style={{ fontSize: "12px" }}>
                    Terminating / Old Pod(s)
                  </strong>
                  <span className="ot-badge ot-badge-warn">SHUTTING DOWN</span>
                </div>
                {podSummary.oldPods.length === 0 ? (
                  <p className="ot-hint">No old_pod_uids recorded in rollout metadata.</p>
                ) : (
                  podSummary.oldPods.map((uid) => {
                    const evs = record.pod_events.filter((e) => e.pod_uid === uid);
                    const reqCount = record.requests.filter((r) => r.pod_uid === uid).length;
                    return (
                      <div key={uid} style={{ display: "grid", gap: "0.25rem" }}>
                        <code className="ot-code-inline">{uid}</code>
                        <span className="ot-hint" style={{ fontSize: "11.5px" }}>
                          {reqCount} requests routed here ·{" "}
                          {evs.length > 0
                            ? evs
                                .map((e) => `${e.kind}@${e.offset_ms}ms`)
                                .join(" → ")
                            : "no pod_events logged"}
                        </span>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="ot-pod-card is-new">
                <div className="ot-mode-option-head">
                  <strong className="mono" style={{ fontSize: "12px" }}>
                    Replacement / Other Pod(s)
                  </strong>
                  <span className="ot-badge ot-badge-ok">ACTIVE TARGET</span>
                </div>
                {podSummary.otherPods.length === 0 ? (
                  <p className="ot-hint">
                    Single-pod local sandbox run (traffic targets the draining pod directly).
                  </p>
                ) : (
                  podSummary.otherPods.map((uid) => {
                    const evs = record.pod_events.filter((e) => e.pod_uid === uid);
                    const reqCount = record.requests.filter((r) => r.pod_uid === uid).length;
                    return (
                      <div key={uid} style={{ display: "grid", gap: "0.25rem" }}>
                        <code className="ot-code-inline">{uid}</code>
                        <span className="ot-hint" style={{ fontSize: "11.5px" }}>
                          {reqCount} requests served ·{" "}
                          {evs.length > 0
                            ? evs.map((e) => `${e.kind}@${e.offset_ms}ms`).join(" → ")
                            : "ready"}
                        </span>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </section>

          {/* Visual Multi-Lane Rollout & Request Gantt Timeline */}
          <section className="ot-card" aria-labelledby="visual-timeline-heading">
            <div className="ot-card-head">
              <div>
                <p className="ot-section-eyebrow">SYNCHRONIZED EXECUTION LANES</p>
                <h2 id="visual-timeline-heading" className="ot-card-title">
                  Rollout &amp; Request Timeline
                </h2>
                <p className="ot-card-sub">
                  Cyan = rollout window · Emerald = completed HTTP 200 · Crimson = dropped · Amber =
                  unobserved timing
                </p>
              </div>
              <span className="ot-badge">SPAN: {formatMs(metrics.maxTimelineMs)}</span>
            </div>

            <div className="ot-timeline-viz">
              {record.rollout && (
                <div className="ot-timeline-row">
                  <span className="ot-timeline-label" style={{ color: "var(--cyan)" }}>
                    ROLLOUT WINDOW
                  </span>
                  <div className="ot-timeline-track">
                    {clocks.patchAckMs !== null && clocks.guardrailCompleteMs !== null && (
                      <div
                        className="ot-timeline-fill bar-rollout"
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
                  <div className="ot-timeline-row" key={req.request_id}>
                    <span className="ot-timeline-label">{req.request_id}</span>
                    <div className="ot-timeline-track">
                      <div
                        className={`ot-timeline-fill ${barClass}`}
                        style={{
                          insetInlineStart: `${leftPct}%`,
                          inlineSize: `${Math.min(100 - leftPct, widthPct)}%`,
                        }}
                      />
                    </div>
                    <span className="ot-timeline-meta">
                      {req.outcome === "completed"
                        ? `200 OK (${formatMs(dur)})`
                        : req.outcome === "failed"
                          ? `FAIL (${req.error_kind ?? req.http_status ?? "err"})`
                          : "UNOBSERVED"}
                    </span>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Interactive In-Flight Request Glyph Stream (Stitch Screen 2) */}
          <section className="ot-card" aria-labelledby="glyph-stream-heading">
            <div className="ot-card-head">
              <div>
                <p className="ot-section-eyebrow">PER-REQUEST DIAGNOSTIC STREAM</p>
                <h2 id="glyph-stream-heading" className="ot-card-title">
                  In-Flight Request Status Glyphs (Click Any Tile to Inspect)
                </h2>
              </div>
              <span className="ot-badge">
                {record.requests.length} REQUESTS · CLICK FOR EXACT TIMESTAMPS
              </span>
            </div>

            {record.requests.length === 0 ? (
              <p className="ot-hint">No requests recorded in this run.</p>
            ) : (
              <>
                <div className="ot-glyph-grid" role="group" aria-label="Request status glyphs">
                  {record.requests.map((req) => {
                    const tone =
                      req.outcome === "completed"
                        ? "ok"
                        : req.outcome === "failed"
                          ? "fail"
                          : "warn";
                    const label =
                      req.outcome === "completed"
                        ? String(req.http_status ?? 200)
                        : req.outcome === "failed"
                          ? req.http_status
                            ? `! ${req.http_status}`
                            : "! RST"
                          : "UNOBS";
                    return (
                      <button
                        key={req.request_id}
                        type="button"
                        className={`ot-glyph-tile tone-${tone}`}
                        aria-pressed={selectedReqId === req.request_id}
                        onClick={() => setSelectedReqId(req.request_id)}
                      >
                        <span>{label}</span>
                        <span className="ot-glyph-sub">{req.request_id}</span>
                      </button>
                    );
                  })}
                </div>

                {inspectedRequest && (
                  <div className="ot-inspector-box" aria-live="polite">
                    <div className="ot-mode-option-head">
                      <strong className="mono" style={{ fontSize: "12.5px", color: "var(--cyan)" }}>
                        REQUEST INSPECTOR :: {inspectedRequest.request_id}
                      </strong>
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
                    </div>
                    <dl className="ot-kv-list">
                      <dt>HTTP Status</dt>
                      <dd>{inspectedRequest.http_status ?? "none observed"}</dd>
                      <dt>Error Kind</dt>
                      <dd>{inspectedRequest.error_kind ?? "none"}</dd>
                      <dt>Offered / Planned</dt>
                      <dd>
                        +{inspectedRequest.offered_offset_ms} ms (planned{" "}
                        {inspectedRequest.planned_duration_ms} ms)
                      </dd>
                      <dt>Sent → Finished</dt>
                      <dd>
                        {inspectedRequest.sent_offset_ms ?? "unobserved"} ms &rarr;{" "}
                        {inspectedRequest.finished_offset_ms ?? "unobserved"} ms (dur{" "}
                        {formatMs(requestDurationMs(inspectedRequest))})
                      </dd>
                      <dt>Served By Pod</dt>
                      <dd>{inspectedRequest.pod_uid ?? "unobserved"}</dd>
                    </dl>
                  </div>
                )}
              </>
            )}
          </section>

          {/* Progressive Disclosures for Full Engineering Data */}
          <details className="ot-disclosure">
            <summary>
              Detailed Request Table ({record.requests.length} requests — filter by saved / dropped)
            </summary>
            <div className="ot-disclosure-body">
              <div className="ot-filter-group">
                {(["all", "completed", "failed", "unobserved"] as OutcomeFilter[]).map((f) => (
                  <button
                    key={f}
                    type="button"
                    className="ot-btn"
                    aria-pressed={outcomeFilter === f}
                    onClick={() => setOutcomeFilter(f)}
                  >
                    {f === "all"
                      ? `All (${metrics.scheduled})`
                      : f === "completed"
                        ? `Saved (${metrics.completed})`
                        : f === "failed"
                          ? `Dropped (${metrics.failed})`
                          : `Unobserved (${metrics.unobserved})`}
                  </button>
                ))}
                <label className="visually-hidden" htmlFor="req-search">
                  Filter requests
                </label>
                <input
                  id="req-search"
                  type="search"
                  className="ot-input"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search ID / error / pod..."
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
                            {req.outcome === "completed"
                              ? "SAVED"
                              : req.outcome === "failed"
                                ? "DROPPED"
                                : "UNOBS"}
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
              Technical Clocks, Latency Percentiles &amp; Frozen HTTP/1.1 Settings (p50:{" "}
              {formatMs(metrics.latency.medianMs)} · p95: {formatMs(metrics.latency.p95Ms)})
            </summary>
            <div className="ot-disclosure-body">
              <div className="ot-two-col">
                <div className="ot-card ot-card-surface1">
                  <h3 className="ot-card-title">Assignment &amp; Applied Mode</h3>
                  <dl className="ot-kv-list">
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
                    <dt>Seed</dt>
                    <dd>{record.seed}</dd>
                    <dt>Exclusions</dt>
                    <dd>{record.exclusions.length > 0 ? record.exclusions.join(", ") : "none"}</dd>
                    <dt>Latency min / max</dt>
                    <dd>
                      {formatMs(metrics.latency.minMs)} / {formatMs(metrics.latency.maxMs)}
                    </dd>
                  </dl>
                </div>

                <div className="ot-card ot-card-surface1">
                  <h3 className="ot-card-title">Dual Rollout Clocks &amp; HTTP/1.1 Settings</h3>
                  <dl className="ot-kv-list">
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

          <details className="ot-disclosure">
            <summary>
              Chronological Pod Lifecycle &amp; Request Event Log ({timeline.length} events)
            </summary>
            <div className="ot-disclosure-body">
              <div
                className="ot-table-wrapper"
                tabIndex={0}
                role="region"
                aria-label="Merged timeline"
              >
                <table className="ot-table">
                  <thead>
                    <tr>
                      <th scope="col" className="num">
                        Offset
                      </th>
                      <th scope="col">Type</th>
                      <th scope="col">Event Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {timeline.map((ev) => (
                      <tr key={ev.id}>
                        <td className="num" style={colLabel("Offset")}>
                          {ev.offsetMs === null ? "unobserved" : `${ev.offsetMs} ms`}
                        </td>
                        <td style={colLabel("Type")}>
                          <span className={`ot-badge ot-badge-${ev.tone}`}>{ev.badge}</span>
                        </td>
                        <td className="mono" style={colLabel("Event Detail")}>
                          {ev.detail}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </details>

          <details className="ot-disclosure">
            <summary>Raw RunRecord v1 JSON Terminal (Schema v{record.schema_version})</summary>
            <div className="ot-disclosure-body">
              <pre className="ot-terminal">{JSON.stringify(record, null, 2)}</pre>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
