// v1 payloads from api/dr_doom_api/models.py (strictly read-only against /api/v1/*).
// Preserves all original web/src/api.ts exports plus Obsidian Telemetry helpers.

export type RunState = "pending" | "running" | "completed" | "canceled" | "error";
export type Source = "lab" | "offline" | "demo" | "replay" | "synthetic";
export type ShutdownModeName = "none" | "prestop_sleep" | "drain_then_exit" | "sleep_then_drain";
export type ProfileName = "long_requests" | "short_api";

export interface HealthStatus {
  status: string;
}

export interface RunSummary {
  run_id: string;
  state: RunState;
  profile: string;
  synthetic: boolean;
  assigned_mode: string;
  requests_total: number;
  requests_completed: number;
  requests_failed: number;
  requests_unobserved: number;
}

export interface RunList {
  schema_version: 1;
  runs: RunSummary[];
}

export interface ClientSettings {
  http_version: string;
  concurrency: number;
  max_connections: number;
  max_keepalive_connections: number;
  timeout_ms: number;
}

export interface RequestEvent {
  request_id: string;
  offered_offset_ms: number;
  planned_duration_ms: number;
  sent_offset_ms: number | null;
  accepted_offset_ms: number | null;
  finished_offset_ms: number | null;
  outcome: "completed" | "failed" | "unobserved";
  http_status: number | null;
  error_kind: string | null;
  pod_uid: string | null;
}

export interface PodEvent {
  pod_uid: string;
  kind: string;
  offset_ms: number;
  applied_mode: string | null;
}

export interface RolloutMeta {
  old_pod_uids: string[];
  planned_offset_ms?: number | null;
  patch_ack_offset_ms?: number | null;
  deployment_complete_offset_ms: number | null;
  guardrail_complete_offset_ms: number | null;
}

export interface RunRecord {
  schema_version: 1;
  synthetic: boolean;
  run_id: string;
  state: RunState;
  profile: string;
  seed: number;
  client_settings?: ClientSettings;
  assignment: {
    identity: string;
    assigned_mode: string;
  };
  requests: RequestEvent[];
  pod_events: PodEvent[];
  rollout: RolloutMeta | null;
  errors: string[];
  exclusions: string[];
  artifacts: string[];
}

/** C06 results payload, experiments/PROTOCOL.md section 7 (C/D interface v1). */
export interface Arm {
  mode: string;
  role: string;
  valid_runs: number;
  conversions: number;
  excluded: {
    fallback: number;
    timing_warning: number;
    mode_mismatch: number;
    evidence: number;
    delivery: number;
  };
  native: {
    win_probability_vs_control: number | null;
    lift_interval: [number, number] | null;
  };
  guardrail_over_60s_rate: number | null;
}

export type ArmResult = Arm;

export type DecisionReason =
  | "no_arm_qualified"
  | "one_arm_qualified"
  | "both_qualified_pairwise_winner"
  | "both_qualified_default_unresolved"
  | "insufficient_sample"
  | "srm_warning";

export interface EnvironmentResult {
  environment: string;
  profile: string;
  arms: Arm[];
  srm_warning: boolean;
  pairwise: {
    computed: boolean;
    p_a_beats_b: number | null;
    label: string;
  };
  decision: {
    selected_mode: string | null;
    reason: DecisionReason;
    unresolved_between_arms: boolean;
    label: string;
  };
  provenance: {
    native: string;
    guardrail: string;
  };
}

export interface Results {
  protocol_version: "c06-v1" | "c06-v1-fallback";
  synthetic: boolean;
  generated_at: string;
  environments: EnvironmentResult[];
}

export const REASON_TEXT: Record<DecisionReason, string> = {
  no_arm_qualified: "No strategy qualified above the control baseline",
  one_arm_qualified: "One treatment strategy qualified over the control baseline",
  both_qualified_pairwise_winner: "Two treatments qualified; pairwise analysis picked a winner",
  both_qualified_default_unresolved: "Two treatments qualified; not separable, default stands",
  insufficient_sample: "Not enough scored runs yet (floor: 50 valid runs/arm)",
  srm_warning: "Sample Ratio Mismatch (SRM) detected; no decision selected",
};

export const excludedTotal = (a: Arm): number =>
  Object.values(a.excluded).reduce((n, v) => n + v, 0);

export const conversionRate = (a: Arm): number | null =>
  a.valid_runs > 0 ? a.conversions / a.valid_runs : null;

export type Fetched<T> =
  | { ok: true; data: T; status: number; latencyMs: number }
  | { ok: false; error: string; status: number | null; latencyMs: number };

async function fetchJson<T>(path: string, init?: RequestInit): Promise<Fetched<T>> {
  const started = performance.now();
  try {
    const res = await fetch(path, init);
    const latencyMs = Math.max(0, Math.round(performance.now() - started));
    const text = await res.text();
    let parsed: unknown = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = null;
    }
    if (res.ok && parsed !== null) {
      return { ok: true, data: parsed as T, status: res.status, latencyMs };
    }
    const errObj = parsed as { error?: string; detail?: string } | null;
    const message = errObj?.error ?? errObj?.detail ?? `HTTP ${res.status}`;
    return { ok: false, error: message, status: res.status, latencyMs };
  } catch (err) {
    const latencyMs = Math.max(0, Math.round(performance.now() - started));
    return { ok: false, error: `api_unreachable: ${String(err)}`, status: null, latencyMs };
  }
}

export function get<T>(path: string): Promise<Fetched<T>> {
  return fetchJson<T>(path);
}

export const getHealth = () => fetchJson<HealthStatus>("/health");
export const getRuns = () => fetchJson<RunList>("/api/v1/runs");
export const getRun = (runId: string) =>
  fetchJson<RunRecord>(`/api/v1/runs/${encodeURIComponent(runId)}`);
export const getResults = () => fetchJson<Results>("/api/v1/results");
export const probeStartRun = () => fetchJson<unknown>("/api/v1/runs", { method: "POST" });

/**
 * Legacy timeline helper preserved for backwards compatibility with existing web/src/api.test.ts.
 * Orders pod and request events by time; requests without a send time are placed last as "missing".
 */
export function timeline(
  run: RunRecord,
): { offset_ms: number | null; label: string; kind: "request" | "pod" | "missing" }[] {
  const rows: { offset_ms: number | null; label: string; kind: "request" | "pod" | "missing" }[] =
    [
      ...run.pod_events.map((p) => ({
        offset_ms: p.offset_ms,
        kind: "pod" as const,
        label: `pod ${p.pod_uid}: ${p.kind}${p.applied_mode ? ` (${p.applied_mode})` : ""}`,
      })),
      ...run.requests.map((q) => ({
        offset_ms: q.sent_offset_ms,
        kind: q.sent_offset_ms === null ? ("missing" as const) : ("request" as const),
        label: `${q.request_id}: ${q.outcome}${q.http_status ? ` ${q.http_status}` : ""}${
          q.error_kind ? ` (${q.error_kind})` : ""
        }`,
      })),
    ];
  return rows.sort((a, b) => (a.offset_ms ?? Infinity) - (b.offset_ms ?? Infinity));
}

export interface TimelineItem {
  id: string;
  offsetMs: number | null;
  category: "pod" | "request" | "unobserved";
  badge: string;
  tone: "ok" | "fail" | "warn" | "info";
  detail: string;
}

export function buildTimeline(run: RunRecord): TimelineItem[] {
  const rows: TimelineItem[] = [
    ...run.pod_events.map((p, idx) => ({
      id: `pod-${idx}-${p.pod_uid}-${p.kind}`,
      offsetMs: p.offset_ms,
      category: "pod" as const,
      badge: "POD",
      tone: "info" as const,
      detail: `${p.pod_uid} · ${p.kind}${p.applied_mode ? ` (${formatModeShortName(p.applied_mode)})` : ""}`,
    })),
    ...run.requests.map((q) => {
      if (q.sent_offset_ms === null || q.outcome === "unobserved") {
        return {
          id: `req-${q.request_id}`,
          offsetMs: null,
          category: "unobserved" as const,
          badge: "UNOBS",
          tone: "warn" as const,
          detail: `${q.request_id} · unobserved${q.error_kind ? ` (${q.error_kind})` : ""}`,
        };
      }
      const isOk = q.outcome === "completed";
      return {
        id: `req-${q.request_id}`,
        offsetMs: q.sent_offset_ms,
        category: "request" as const,
        badge: isOk ? `HTTP ${q.http_status ?? 200}` : "FAIL",
        tone: isOk ? ("ok" as const) : ("fail" as const),
        detail: `${q.request_id} · ${q.outcome}${q.error_kind ? ` (${q.error_kind})` : ""}${
          q.pod_uid ? ` @ ${q.pod_uid}` : ""
        }`,
      };
    }),
  ];
  return rows.sort((a, b) => (a.offsetMs ?? Infinity) - (b.offsetMs ?? Infinity));
}

export interface RolloutClocks {
  patchAckMs: number | null;
  deploymentCompleteMs: number | null;
  guardrailCompleteMs: number | null;
  deploymentDurationMs: number | null;
  guardrailDurationMs: number | null;
  guardrailOver60s: boolean | null;
}

export function computeRolloutClocks(rollout: RolloutMeta | null): RolloutClocks {
  if (!rollout) {
    return {
      patchAckMs: null,
      deploymentCompleteMs: null,
      guardrailCompleteMs: null,
      deploymentDurationMs: null,
      guardrailDurationMs: null,
      guardrailOver60s: null,
    };
  }
  const ack = rollout.patch_ack_offset_ms ?? rollout.planned_offset_ms ?? null;
  const deploy = rollout.deployment_complete_offset_ms;
  const guardrail = rollout.guardrail_complete_offset_ms;
  const deploymentDurationMs =
    ack !== null && deploy !== null && deploy >= ack ? deploy - ack : deploy;
  const guardrailDurationMs =
    ack !== null && guardrail !== null && guardrail >= ack ? guardrail - ack : guardrail;
  return {
    patchAckMs: ack,
    deploymentCompleteMs: deploy,
    guardrailCompleteMs: guardrail,
    deploymentDurationMs,
    guardrailDurationMs,
    guardrailOver60s: guardrailDurationMs === null ? null : guardrailDurationMs > 60_000,
  };
}

export interface LatencyStats {
  observedCount: number;
  minMs: number | null;
  medianMs: number | null;
  p95Ms: number | null;
  maxMs: number | null;
}

export interface RunMetrics {
  scheduled: number;
  completed: number;
  failed: number;
  unobserved: number;
  completionRate: number | null;
  failureRate: number | null;
  appliedModes: string[];
  modeMatchesAssigned: boolean | null;
  latency: LatencyStats;
  errorKinds: Record<string, number>;
  maxTimelineMs: number;
}

export function requestDurationMs(req: RequestEvent): number | null {
  if (req.sent_offset_ms === null || req.finished_offset_ms === null) return null;
  if (req.finished_offset_ms < req.sent_offset_ms) return null;
  return req.finished_offset_ms - req.sent_offset_ms;
}

function percentile(sorted: number[], p: number): number {
  if (sorted.length === 0) return 0;
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
  return sorted[idx];
}

export function computeRunMetrics(run: RunRecord): RunMetrics {
  let completed = 0;
  let failed = 0;
  let unobserved = 0;
  const durations: number[] = [];
  const errorKinds: Record<string, number> = {};
  let maxTimelineMs = 0;

  for (const r of run.requests) {
    if (r.outcome === "completed") completed += 1;
    else if (r.outcome === "failed") failed += 1;
    else unobserved += 1;

    if (r.error_kind) {
      errorKinds[r.error_kind] = (errorKinds[r.error_kind] ?? 0) + 1;
    }

    const dur = requestDurationMs(r);
    if (dur !== null && r.outcome === "completed") {
      durations.push(dur);
    }

    for (const c of [
      r.offered_offset_ms + r.planned_duration_ms,
      r.sent_offset_ms ?? 0,
      r.finished_offset_ms ?? 0,
    ]) {
      if (c > maxTimelineMs) maxTimelineMs = c;
    }
  }

  for (const pe of run.pod_events) {
    if (pe.offset_ms > maxTimelineMs) maxTimelineMs = pe.offset_ms;
  }
  if (run.rollout) {
    for (const v of [
      run.rollout.planned_offset_ms ?? 0,
      run.rollout.patch_ack_offset_ms ?? 0,
      run.rollout.deployment_complete_offset_ms ?? 0,
      run.rollout.guardrail_complete_offset_ms ?? 0,
    ]) {
      if (v > maxTimelineMs) maxTimelineMs = v;
    }
  }

  durations.sort((a, b) => a - b);
  const scheduled = run.requests.length;
  const appliedModes = Array.from(
    new Set(
      run.pod_events
        .map((p) => p.applied_mode)
        .filter((m): m is string => typeof m === "string" && m.length > 0),
    ),
  );
  const modeMatchesAssigned =
    appliedModes.length === 0
      ? null
      : appliedModes.every((m) => m === run.assignment.assigned_mode);

  return {
    scheduled,
    completed,
    failed,
    unobserved,
    completionRate: scheduled > 0 ? completed / scheduled : null,
    failureRate: scheduled > 0 ? failed / scheduled : null,
    appliedModes,
    modeMatchesAssigned,
    latency: {
      observedCount: durations.length,
      minMs: durations.length > 0 ? durations[0] : null,
      medianMs: durations.length > 0 ? percentile(durations, 50) : null,
      p95Ms: durations.length > 0 ? percentile(durations, 95) : null,
      maxMs: durations.length > 0 ? durations[durations.length - 1] : null,
    },
    errorKinds,
    maxTimelineMs: Math.max(1, maxTimelineMs),
  };
}

export function formatMs(ms: number | null): string {
  if (ms === null) return "N/A";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s (${Math.round(ms)} ms)`;
}

export function formatPct(ratio: number | null): string {
  if (ratio === null) return "not reported";
  return `${(ratio * 100).toFixed(1)}%`;
}

export function formatLiftInterval(interval: [number, number] | null): string {
  if (!interval) return "not reported";
  return `[${(interval[0] * 100).toFixed(1)}%, ${(interval[1] * 100).toFixed(1)}%]`;
}

export interface ModeGuideItem {
  id: ShutdownModeName;
  label: string;
  shortLabel: string;
  role: string;
  riskTag: string;
  tone: "ok" | "fail" | "warn" | "info";
  plainEnglish: string;
  whatHappensToUsers: string;
  usesSleep: boolean;
  usesDrain: boolean;
}

export const MODE_GUIDE: Record<ShutdownModeName, ModeGuideItem> = {
  none: {
    id: "none",
    label: "Immediate Exit",
    shortLabel: "Immediate Exit",
    role: "Broken Baseline",
    riskTag: "DROPS TRAFFIC",
    tone: "fail",
    plainEnglish:
      "Terminates the pod immediately when Kubernetes sends SIGTERM without waiting for endpoint removal or active work.",
    whatHappensToUsers:
      "Every active HTTP/1.1 request still running on the old pod is severed mid-flight with a connection reset.",
    usesSleep: false,
    usesDrain: false,
  },
  prestop_sleep: {
    id: "prestop_sleep",
    label: "Pre-Stop Sleep Only",
    shortLabel: "Pre-Stop Sleep",
    role: "Control Strategy",
    riskTag: "DROPS SLOW REQUESTS",
    tone: "warn",
    plainEnglish:
      "Pauses during the pre-stop hook so Kubernetes stops routing new traffic, then exits on SIGTERM without draining active work.",
    whatHappensToUsers:
      "Fast requests finish during the sleep window, but long-running jobs (14–20 s) are still cut off when SIGTERM hits.",
    usesSleep: true,
    usesDrain: false,
  },
  drain_then_exit: {
    id: "drain_then_exit",
    label: "Immediate Graceful Drain",
    shortLabel: "Immediate Drain",
    role: "Treatment A",
    riskTag: "LATE-ARRIVAL RISK",
    tone: "info",
    plainEnglish:
      "Skips the pre-stop pause, stops accepting new connections on SIGTERM, and waits for already-running requests to finish.",
    whatHappensToUsers:
      "Requests already inside the pod finish safely, but new traffic arriving before routing tables update can hit connection refusals.",
    usesSleep: false,
    usesDrain: true,
  },
  sleep_then_drain: {
    id: "sleep_then_drain",
    label: "Coordinated Sleep & Drain",
    shortLabel: "Sleep & Drain",
    role: "Treatment B (Safest)",
    riskTag: "SAFEST · 0 DROPS",
    tone: "ok",
    plainEnglish:
      "Waits during pre-stop for Kubernetes routing to clear, signals Connection: close, and drains every active request before exiting.",
    whatHappensToUsers:
      "Both short API calls and long-running jobs finish cleanly with zero dropped responses inside the 60-second handoff budget.",
    usesSleep: true,
    usesDrain: true,
  },
};

export function formatModeName(mode: string): string {
  if (mode in MODE_GUIDE) {
    return MODE_GUIDE[mode as ShutdownModeName].label;
  }
  return mode
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function formatModeShortName(mode: string): string {
  if (mode in MODE_GUIDE) {
    return MODE_GUIDE[mode as ShutdownModeName].shortLabel;
  }
  return formatModeName(mode);
}

export function formatProfileName(profile: string): string {
  if (profile === "long_requests") return "Long-Running Requests";
  if (profile === "short_api") return "Short API Calls";
  return profile
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export interface PlainVerdict {
  headline: string;
  detail: string;
  tone: "ok" | "fail" | "warn";
}

export function describeRunVerdict(run: RunRecord): PlainVerdict {
  const m = computeRunMetrics(run);
  const modeLabel = formatModeName(run.assignment.assigned_mode);
  if (m.scheduled === 0) {
    return {
      headline: "NO TRAFFIC RECORDED",
      detail: "This run has zero scheduled requests, so shutdown safety cannot be judged.",
      tone: "warn",
    };
  }
  if (m.failed === 0 && m.unobserved === 0) {
    return {
      headline: `ALL ${m.completed} OF ${m.scheduled} REQUESTS SAVED`,
      detail: `Zero users lost their request during the pod replacement under ${modeLabel}.`,
      tone: "ok",
    };
  }
  if (m.failed > 0) {
    return {
      headline: `${m.failed} OF ${m.scheduled} REQUESTS DROPPED`,
      detail: `Only ${m.completed} succeeded; ${m.failed} failed during pod shutdown${
        m.unobserved > 0 ? ` and ${m.unobserved} were never observed` : ""
      }.`,
      tone: "fail",
    };
  }
  return {
    headline: `INCOMPLETE DATA (${m.unobserved} UNKNOWN)`,
    detail: `${m.completed} succeeded and 0 failed, but ${m.unobserved} requests never produced an observed answer (counted separately, never assumed safe).`,
    tone: "warn",
  };
}

export interface RunsTelemetryAggregate {
  totalRuns: number;
  scorableRuns: number;
  zeroDropRuns: number;
  runsWithDrops: number;
  runsWithUnobserved: number;
  zeroDropRate: number | null;
  totalRequests: number;
  totalCompleted: number;
  totalFailed: number;
  totalUnobserved: number;
  requestSurvivalRate: number | null;
  worstDropRun: {
    run_id: string;
    requests_failed: number;
    requests_total: number;
    assigned_mode: string;
  } | null;
}

export function aggregateRunsTelemetry(runs: RunSummary[]): RunsTelemetryAggregate {
  let scorableRuns = 0;
  let zeroDropRuns = 0;
  let runsWithDrops = 0;
  let runsWithUnobserved = 0;
  let totalRequests = 0;
  let totalCompleted = 0;
  let totalFailed = 0;
  let totalUnobserved = 0;
  let worstDropRun: RunsTelemetryAggregate["worstDropRun"] = null;

  for (const r of runs) {
    totalRequests += r.requests_total;
    totalCompleted += r.requests_completed;
    totalFailed += r.requests_failed;
    totalUnobserved += r.requests_unobserved;

    if (r.requests_total > 0) {
      scorableRuns += 1;
      if (r.requests_failed === 0 && r.requests_unobserved === 0) {
        zeroDropRuns += 1;
      }
    }
    if (r.requests_failed > 0) {
      runsWithDrops += 1;
      if (!worstDropRun || r.requests_failed > worstDropRun.requests_failed) {
        worstDropRun = {
          run_id: r.run_id,
          requests_failed: r.requests_failed,
          requests_total: r.requests_total,
          assigned_mode: r.assigned_mode,
        };
      }
    }
    if (r.requests_unobserved > 0) {
      runsWithUnobserved += 1;
    }
  }

  return {
    totalRuns: runs.length,
    scorableRuns,
    zeroDropRuns,
    runsWithDrops,
    runsWithUnobserved,
    zeroDropRate: scorableRuns > 0 ? zeroDropRuns / scorableRuns : null,
    totalRequests,
    totalCompleted,
    totalFailed,
    totalUnobserved,
    requestSurvivalRate: totalRequests > 0 ? totalCompleted / totalRequests : null,
    worstDropRun,
  };
}

export interface StrategyBreakdownItem extends RunsTelemetryAggregate {
  mode: string;
  label: string;
  shortLabel: string;
}

export function summarizeRunsByStrategy(runs: RunSummary[]): StrategyBreakdownItem[] {
  const grouped = new Map<string, RunSummary[]>();
  for (const r of runs) {
    const list = grouped.get(r.assigned_mode);
    if (list) list.push(r);
    else grouped.set(r.assigned_mode, [r]);
  }

  const items: StrategyBreakdownItem[] = [];
  for (const [mode, modeRuns] of grouped.entries()) {
    const agg = aggregateRunsTelemetry(modeRuns);
    items.push({
      ...agg,
      mode,
      label: formatModeName(mode),
      shortLabel: formatModeShortName(mode),
    });
  }

  items.sort((a, b) => {
    const aHas = a.scorableRuns > 0 ? 1 : 0;
    const bHas = b.scorableRuns > 0 ? 1 : 0;
    if (bHas !== aHas) return bHas - aHas;
    const rateDiff = (b.zeroDropRate ?? -1) - (a.zeroDropRate ?? -1);
    if (Math.abs(rateDiff) > 1e-9) return rateDiff;
    const survDiff = (b.requestSurvivalRate ?? -1) - (a.requestSurvivalRate ?? -1);
    if (Math.abs(survDiff) > 1e-9) return survDiff;
    if (a.totalFailed !== b.totalFailed) return a.totalFailed - b.totalFailed;
    return b.scorableRuns - a.scorableRuns;
  });

  return items;
}

export function pickBestStrategySummary(runs: RunSummary[]): StrategyBreakdownItem | null {
  const ranked = summarizeRunsByStrategy(runs);
  return ranked.find((item) => item.scorableRuns > 0) ?? ranked[0] ?? null;
}
