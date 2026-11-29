/**
 * Typed client and pure metric helpers for Dr Doom's read-only FastAPI v1 backend
 * (`api/dr_doom_api/app.py` & `api/dr_doom_api/models.py`).
 *
 * Truthfulness invariants:
 * - Never fabricate missing/null measurements; unobserved timestamps render as null / N/A.
 * - Completed, failed, and unobserved requests are always kept strictly separate.
 * - Supports both `c06-v1` and `c06-v1-fallback` protocol payloads cleanly.
 */

export type RunState = "pending" | "running" | "completed" | "canceled" | "error";

export interface ClientSettings {
  http_version: "1.1";
  concurrency: number;
  max_connections: number;
  max_keepalive_connections: number;
  timeout_ms: number;
}

export interface Assignment {
  identity: string;
  assigned_mode: string;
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

export interface Rollout {
  old_pod_uids: string[];
  planned_offset_ms: number | null;
  patch_ack_offset_ms: number | null;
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
  client_settings: ClientSettings;
  assignment: Assignment;
  requests: RequestEvent[];
  pod_events: PodEvent[];
  rollout: Rollout | null;
  errors: string[];
  exclusions: string[];
  artifacts: string[];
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

export interface ExcludedRuns {
  fallback: number;
  timing_warning: number;
  mode_mismatch: number;
  evidence: number;
  delivery: number;
}

export interface NativeStatistics {
  win_probability_vs_control: number | null;
  lift_interval: [number, number] | null;
}

export interface ArmResult {
  mode: string;
  role: string;
  valid_runs: number;
  conversions: number;
  excluded: ExcludedRuns;
  native: NativeStatistics;
  guardrail_over_60s_rate: number | null;
}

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
  arms: ArmResult[];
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
  protocol_version: string;
  synthetic: boolean;
  generated_at: string;
  environments: EnvironmentResult[];
}

export interface HealthStatus {
  status: string;
}

export type Fetched<T> =
  | { ok: true; data: T; status: number; latencyMs: number }
  | { ok: false; error: string; status: number | null; latencyMs: number };

export const REASON_LABELS: Record<DecisionReason, string> = {
  no_arm_qualified: "No strategy beat control under all 4 criteria",
  one_arm_qualified: "Exactly one strategy qualified over control",
  both_qualified_pairwise_winner: "Both strategies beat control; pairwise ledger check picked one",
  both_qualified_default_unresolved: "Both strategies beat control; pairwise unresolved, default stands",
  insufficient_sample: "Not enough scored runs yet (floor: 50 valid runs/arm)",
  srm_warning: "Sample Ratio Mismatch (SRM) detected; decision withheld",
};

export async function fetchJson<T>(
  path: string,
  init?: RequestInit,
): Promise<Fetched<T>> {
  const started = performance.now();
  try {
    const response = await fetch(path, init);
    const latencyMs = Math.round(performance.now() - started);
    const text = await response.text();
    let parsed: unknown = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = null;
    }
    if (response.ok) {
      return { ok: true, data: parsed as T, status: response.status, latencyMs };
    }
    const errObj = parsed as { error?: string; detail?: string } | null;
    const msg =
      errObj?.detail && errObj?.error && errObj.detail !== errObj.error
        ? `${errObj.error}: ${errObj.detail}`
        : errObj?.error ?? errObj?.detail ?? `HTTP ${response.status}`;
    return { ok: false, error: msg, status: response.status, latencyMs };
  } catch (err) {
    const latencyMs = Math.round(performance.now() - started);
    return {
      ok: false,
      error: `api_unreachable: ${err instanceof Error ? err.message : String(err)}`,
      status: null,
      latencyMs,
    };
  }
}

export const getHealth = () => fetchJson<HealthStatus>("/health");
export const getRuns = () => fetchJson<RunList>("/api/v1/runs");
export const getRun = (runId: string) =>
  fetchJson<RunRecord>(`/api/v1/runs/${encodeURIComponent(runId)}`);
export const getResults = () => fetchJson<Results>("/api/v1/results");
export const probeStartRun = () =>
  fetchJson<unknown>("/api/v1/runs", { method: "POST" });

/** Pure metric helpers */

export function excludedTotal(arm: ArmResult): number {
  const e = arm.excluded;
  return e.fallback + e.timing_warning + e.mode_mismatch + e.evidence + e.delivery;
}

export function conversionRate(arm: ArmResult): number | null {
  if (arm.valid_runs <= 0) return null;
  return arm.conversions / arm.valid_runs;
}

export interface RolloutClocks {
  patchAckMs: number | null;
  deploymentCompleteMs: number | null;
  guardrailCompleteMs: number | null;
  deploymentDurationMs: number | null;
  guardrailDurationMs: number | null;
  guardrailOver60s: boolean | null;
}

export function computeRolloutClocks(rollout: Rollout | null): RolloutClocks {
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
  const patch = rollout.patch_ack_offset_ms;
  const deploy = rollout.deployment_complete_offset_ms;
  const guardrail = rollout.guardrail_complete_offset_ms;
  const deploymentDurationMs =
    patch !== null && deploy !== null && deploy >= patch ? deploy - patch : null;
  const guardrailDurationMs =
    patch !== null && guardrail !== null && guardrail >= patch ? guardrail - patch : null;
  return {
    patchAckMs: patch,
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

    const candidates = [
      r.offered_offset_ms + r.planned_duration_ms,
      r.sent_offset_ms ?? 0,
      r.finished_offset_ms ?? 0,
    ];
    for (const c of candidates) {
      if (c > maxTimelineMs) maxTimelineMs = c;
    }
  }

  for (const pe of run.pod_events) {
    if (pe.offset_ms > maxTimelineMs) maxTimelineMs = pe.offset_ms;
  }
  if (run.rollout) {
    for (const v of [
      run.rollout.planned_offset_ms,
      run.rollout.patch_ack_offset_ms,
      run.rollout.deployment_complete_offset_ms,
      run.rollout.guardrail_complete_offset_ms,
    ]) {
      if (v !== null && v > maxTimelineMs) maxTimelineMs = v;
    }
  }

  durations.sort((a, b) => a - b);
  const latency: LatencyStats =
    durations.length > 0
      ? {
          observedCount: durations.length,
          minMs: durations[0],
          medianMs: percentile(durations, 50),
          p95Ms: percentile(durations, 95),
          maxMs: durations[durations.length - 1],
        }
      : { observedCount: 0, minMs: null, medianMs: null, p95Ms: null, maxMs: null };

  const appliedModes = Array.from(
    new Set(
      run.pod_events
        .map((e) => e.applied_mode)
        .filter((m): m is string => typeof m === "string" && m.length > 0),
    ),
  );
  const modeMatchesAssigned =
    appliedModes.length === 0
      ? null
      : appliedModes.every((m) => m === run.assignment.assigned_mode);

  const scheduled = run.requests.length;
  return {
    scheduled,
    completed,
    failed,
    unobserved,
    completionRate: scheduled > 0 ? completed / scheduled : null,
    failureRate: scheduled > 0 ? failed / scheduled : null,
    appliedModes,
    modeMatchesAssigned,
    latency,
    errorKinds,
    maxTimelineMs: Math.max(1, maxTimelineMs),
  };
}

export interface TimelineEntry {
  id: string;
  offsetMs: number | null;
  category: "pod" | "request" | "unobserved";
  badge: string;
  detail: string;
  tone: "ok" | "fail" | "warn" | "info";
}

export function buildTimeline(run: RunRecord): TimelineEntry[] {
  const entries: TimelineEntry[] = [
    ...run.pod_events.map((p, idx) => ({
      id: `pod-${idx}-${p.pod_uid}-${p.offset_ms}`,
      offsetMs: p.offset_ms,
      category: "pod" as const,
      badge: "POD",
      detail: `${p.kind}${p.applied_mode ? ` -> ${p.applied_mode}` : ""} (${p.pod_uid})`,
      tone: (p.kind === "shutdown_mode_applied" ? "info" : "ok") as "info" | "ok",
    })),
    ...run.requests.map((r) => {
      const missingTime = r.sent_offset_ms === null;
      const tone: TimelineEntry["tone"] =
        r.outcome === "completed" ? "ok" : r.outcome === "failed" ? "fail" : "warn";
      const suffix = [
        r.http_status !== null ? `HTTP ${r.http_status}` : null,
        r.error_kind ? `error=${r.error_kind}` : null,
        r.pod_uid ? `pod=${r.pod_uid}` : null,
      ]
        .filter(Boolean)
        .join(" | ");
      return {
        id: `req-${r.request_id}`,
        offsetMs: r.sent_offset_ms,
        category: missingTime ? ("unobserved" as const) : ("request" as const),
        badge: r.outcome === "completed" ? "REQ OK" : r.outcome === "failed" ? "REQ FAIL" : "UNOBS",
        detail: `${r.request_id}: ${r.outcome}${suffix ? ` (${suffix})` : ""}`,
        tone,
      };
    }),
  ];
  return entries.sort((a, b) => (a.offsetMs ?? Number.POSITIVE_INFINITY) - (b.offsetMs ?? Number.POSITIVE_INFINITY));
}

export function formatMs(ms: number | null): string {
  if (ms === null) return "N/A";
  if (ms >= 10_000) return `${(ms / 1000).toFixed(2)} s (${ms} ms)`;
  return `${ms} ms`;
}

export function formatPct(ratio: number | null): string {
  if (ratio === null) return "not reported";
  return `${(ratio * 100).toFixed(1)}%`;
}

export function formatLiftInterval(interval: [number, number] | null): string {
  if (!interval) return "not reported";
  return `[${(interval[0] * 100).toFixed(1)}%, ${(interval[1] * 100).toFixed(1)}%]`;
}

/** Manual Feature-Flag Sandbox (/dev-api/*) & Plain-English Explainers */

export type ShutdownModeName =
  | "none"
  | "prestop_sleep"
  | "drain_then_exit"
  | "sleep_then_drain";

export type ProfileName = "short_api" | "long_requests";

export interface DevHealth {
  status: string;
  sandbox_mode: string;
  time_scale: number;
  flagsmith_keys_used: boolean;
}

export interface ManualFlagState {
  rehearsals_enabled: boolean;
  shutdown_mode: ShutdownModeName;
  prestop_sleep_seconds: number;
  drain_timeout_seconds: number;
  profile: ProfileName;
  synthetic_users: number;
  concurrency: number;
  slow_request_pct: number;
  revision: number;
  updated_at: string;
}

export interface ManualFlagUpdate {
  rehearsals_enabled?: boolean;
  shutdown_mode?: ShutdownModeName;
  prestop_sleep_seconds?: number;
  drain_timeout_seconds?: number;
  profile?: ProfileName;
  synthetic_users?: number;
  concurrency?: number;
  slow_request_pct?: number;
}

export interface SyntheticLoadPreset {
  id: string;
  label: string;
  synthetic_users: number;
  concurrency: number;
  slow_request_pct: number;
}

export const SYNTHETIC_LOAD_PRESETS: readonly SyntheticLoadPreset[] = [
  { id: "light", label: "Light (12)", synthetic_users: 12, concurrency: 12, slow_request_pct: 25 },
  { id: "standard", label: "Standard (24)", synthetic_users: 24, concurrency: 24, slow_request_pct: 25 },
  { id: "heavy", label: "Heavy (48)", synthetic_users: 48, concurrency: 48, slow_request_pct: 25 },
  { id: "burst", label: "Burst (80)", synthetic_users: 80, concurrency: 64, slow_request_pct: 20 },
  { id: "max", label: "Max (100)", synthetic_users: 100, concurrency: 64, slow_request_pct: 25 },
];

export interface SandboxRunResponse {
  flags: ManualFlagState;
  summary: RunSummary;
  record: RunRecord;
  time_scale: number;
}

export interface SandboxComparisonRow {
  mode: ShutdownModeName;
  summary: RunSummary;
  record: RunRecord;
}

export interface SandboxCompareResponse {
  flags: ManualFlagState;
  time_scale: number;
  comparisons: SandboxComparisonRow[];
}

export interface SandboxBatchArmSummary {
  identities: number;
  zero_drop_runs: number;
  requests_total: number;
  requests_completed: number;
  requests_failed: number;
  requests_unobserved: number;
  survival_rate: number | null;
}

export interface SandboxBatchRow {
  identity: string;
  mode: ShutdownModeName;
  seed: number;
  summary: RunSummary;
  record: RunRecord;
}

export interface SandboxBatchResponse {
  batch_id: string;
  synthetic: boolean;
  flags: ManualFlagState;
  time_scale: number;
  identity_count: number;
  arms: Record<string, SandboxBatchArmSummary>;
  runs: SandboxBatchRow[];
}

export interface SandboxRunList {
  schema_version: 1;
  runs: RunSummary[];
  records: Record<string, RunRecord>;
}

export interface KindRehearseResponse {
  verdict: "pass" | "fail" | "inconclusive";
  exit_code: number;
  mode: ShutdownModeName;
  profile: ProfileName;
  seed: number;
  out_dir: string;
  published_path: string;
  summary: RunSummary;
  record: RunRecord;
  stdout: string;
}

export const getDevHealth = () => fetchJson<DevHealth>("/dev-api/health");
export const getManualFlags = () => fetchJson<ManualFlagState>("/dev-api/flags");
export const updateManualFlags = (patch: ManualFlagUpdate) =>
  fetchJson<ManualFlagState>("/dev-api/flags", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
export const triggerSandboxRun = (seed = 108, override_mode?: ShutdownModeName) =>
  fetchJson<SandboxRunResponse>("/dev-api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seed, ...(override_mode ? { override_mode } : {}) }),
  });
export const triggerCompareAll = (seed = 108) =>
  fetchJson<SandboxCompareResponse>("/dev-api/compare-all", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seed }),
  });
export const triggerSimulateBatch = (
  identity_count = 6,
  seed_start = 900001,
  profile?: ProfileName,
) =>
  fetchJson<SandboxBatchResponse>("/dev-api/simulate-batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ identity_count, seed_start, ...(profile ? { profile } : {}) }),
  });
export const triggerKindRehearse = (options?: {
  mode?: ShutdownModeName;
  profile?: ProfileName;
  seed?: number;
}) =>
  fetchJson<KindRehearseResponse>("/dev-api/kind-rehearse", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...(options?.mode ? { mode: options.mode } : {}),
      ...(options?.profile ? { profile: options.profile } : {}),
      ...(options?.seed ? { seed: options.seed } : {}),
    }),
  });
export const getSandboxRuns = () => fetchJson<SandboxRunList>("/dev-api/runs");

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

export interface SandboxProfileArmStats extends StrategyBreakdownItem {
  mode: "prestop_sleep" | "sleep_then_drain" | "drain_then_exit";
  role: "control" | "treatment";
}

export interface SandboxProfileEvaluation {
  profile: ProfileName;
  profileLabel: string;
  minRunsPerArm: number;
  ready: boolean;
  totalRuns: number;
  arms: SandboxProfileArmStats[];
  winnerMode: "prestop_sleep" | "sleep_then_drain" | "drain_then_exit" | null;
  tiedCleanModes: ("prestop_sleep" | "sleep_then_drain" | "drain_then_exit")[];
  headline: string;
  detail: string;
}

const SANDBOX_BENCHMARK_ARMS: readonly {
  mode: "prestop_sleep" | "sleep_then_drain" | "drain_then_exit";
  role: "control" | "treatment";
  tieRank: number;
}[] = [
  { mode: "prestop_sleep", role: "control", tieRank: 1 },
  { mode: "sleep_then_drain", role: "treatment", tieRank: 3 },
  { mode: "drain_then_exit", role: "treatment", tieRank: 2 },
];

export function evaluateSandboxProfile(
  runs: RunSummary[],
  profile: ProfileName,
  minRunsPerArm = 2,
): SandboxProfileEvaluation {
  const profileRuns = runs.filter((r) => r.profile === profile);
  const arms: SandboxProfileArmStats[] = SANDBOX_BENCHMARK_ARMS.map(({ mode, role }) => {
    const modeRuns = profileRuns.filter((r) => r.assigned_mode === mode);
    const agg = aggregateRunsTelemetry(modeRuns);
    return {
      ...agg,
      mode,
      role,
      label: formatModeName(mode),
      shortLabel: formatModeShortName(mode),
    };
  });

  const totalRuns = arms.reduce((acc, a) => acc + a.scorableRuns, 0);
  const ready = arms.every((a) => a.scorableRuns >= minRunsPerArm);
  const profileLabel = formatProfileName(profile);

  if (!ready) {
    const missing = arms
      .filter((a) => a.scorableRuns < minRunsPerArm)
      .map((a) => `${a.shortLabel} (${a.scorableRuns}/${minRunsPerArm})`)
      .join(", ");
    return {
      profile,
      profileLabel,
      minRunsPerArm,
      ready: false,
      totalRuns,
      arms,
      winnerMode: null,
      tiedCleanModes: [],
      headline: `Need at least ${minRunsPerArm} sandbox runs per strategy arm`,
      detail: `Missing sample floor on ${profileLabel}: ${missing}. Click Run 9-Run Benchmark to execute 3 live HTTP/1.1 runs per arm.`,
    };
  }

  const tieRankOf = (mode: string) =>
    SANDBOX_BENCHMARK_ARMS.find((a) => a.mode === mode)?.tieRank ?? 0;

  const ranked = [...arms].sort((a, b) => {
    const rateDiff = (b.zeroDropRate ?? -1) - (a.zeroDropRate ?? -1);
    if (Math.abs(rateDiff) > 1e-9) return rateDiff;
    const survDiff = (b.requestSurvivalRate ?? -1) - (a.requestSurvivalRate ?? -1);
    if (Math.abs(survDiff) > 1e-9) return survDiff;
    if (a.totalFailed !== b.totalFailed) return a.totalFailed - b.totalFailed;
    return tieRankOf(b.mode) - tieRankOf(a.mode);
  });

  const top = ranked[0];
  const control = arms.find((a) => a.mode === "prestop_sleep") ?? ranked[ranked.length - 1];
  const tiedCleanModes = arms
    .filter((a) => a.zeroDropRate === 1 && a.totalFailed === 0 && a.totalUnobserved === 0)
    .map((a) => a.mode);

  const isCleanTie = tiedCleanModes.length > 1 && tiedCleanModes.includes(top.mode);
  const headline = isCleanTie
    ? `${top.label} selected (100% zero-drop with full pre-stop + drain protection)`
    : `${top.label} leads ${profileLabel} at ${formatPct(top.zeroDropRate)} zero-drop`;

  const detail = isCleanTie
    ? `${tiedCleanModes.map(formatModeShortName).join(" and ")} all achieved 100.0% zero-drop across ${top.scorableRuns} runs each; ${top.label} is preferred because it guards against both endpoint lag and slow jobs.`
    : `${top.label} completed ${top.totalCompleted}/${top.totalRequests} requests (${top.zeroDropRuns}/${top.scorableRuns} zero-drop runs) vs ${control.label} at ${formatPct(control.zeroDropRate)} (${control.totalFailed} dropped).`;

  return {
    profile,
    profileLabel,
    minRunsPerArm,
    ready: true,
    totalRuns,
    arms,
    winnerMode: top.mode,
    tiedCleanModes,
    headline,
    detail,
  };
}
