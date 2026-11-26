// v1 payloads from api/dr_doom_api/models.py. Keep in sync with that file.

export type RunState = "pending" | "running" | "completed" | "canceled" | "error";
export type Source = "lab" | "offline" | "demo" | "replay" | "synthetic";

export interface RunSummary {
  run_id: string; state: RunState; profile: string; synthetic: boolean; assigned_mode: string;
  requests_total: number; requests_completed: number; requests_failed: number; requests_unobserved: number;
}

export interface RequestEvent {
  request_id: string; offered_offset_ms: number; planned_duration_ms: number;
  sent_offset_ms: number | null; accepted_offset_ms: number | null; finished_offset_ms: number | null;
  outcome: "completed" | "failed" | "unobserved"; http_status: number | null; error_kind: string | null;
  pod_uid: string | null;
}

export interface PodEvent { pod_uid: string; kind: string; offset_ms: number; applied_mode: string | null }

export interface RunRecord {
  schema_version: 1; synthetic: boolean; run_id: string; state: RunState; profile: string; seed: number;
  assignment: { identity: string; assigned_mode: string };
  requests: RequestEvent[]; pod_events: PodEvent[];
  rollout: { old_pod_uids: string[]; deployment_complete_offset_ms: number | null; guardrail_complete_offset_ms: number | null } | null;
  errors: string[]; exclusions: string[]; artifacts: string[];
}

export interface ProfileResult {
  profile: string;
  arms: { mode: string; runs: number; eligible_runs: number; dropped_requests: number }[];
  native_statistics: Record<string, unknown> | null; guardrail_source: string | null; tie_break: string | null;
  decision: "winner" | "control" | "inconclusive" | "unavailable"; decision_reason: string; winner_mode: string | null;
}

export interface Results { schema_version: 1; synthetic: boolean; source: Source; profiles: ProfileResult[]; exclusions: string[] }

export type Fetched<T> = { ok: true; data: T } | { ok: false; error: string };

export async function get<T>(path: string): Promise<Fetched<T>> {
  try {
    const r = await fetch(path);
    const body = await r.json();
    return r.ok ? { ok: true, data: body as T } : { ok: false, error: body.error ?? `HTTP ${r.status}` };
  } catch (e) {
    return { ok: false, error: `api_unreachable: ${String(e)}` };
  }
}

/** Timeline rows for a run, ordered by time. Requests without a send time are "not observed". */
export function timeline(run: RunRecord): { offset_ms: number | null; label: string; kind: "request" | "pod" | "missing" }[] {
  const rows: { offset_ms: number | null; label: string; kind: "request" | "pod" | "missing" }[] = [
    ...run.pod_events.map((p) => ({
      offset_ms: p.offset_ms, kind: "pod" as const,
      label: `pod ${p.pod_uid}: ${p.kind}${p.applied_mode ? ` (${p.applied_mode})` : ""}`,
    })),
    ...run.requests.map((q) => ({
      offset_ms: q.sent_offset_ms,
      kind: q.sent_offset_ms === null ? ("missing" as const) : ("request" as const),
      label: `${q.request_id}: ${q.outcome}${q.http_status ? ` ${q.http_status}` : ""}${q.error_kind ? ` (${q.error_kind})` : ""}`,
    })),
  ];
  return rows.sort((a, b) => (a.offset_ms ?? Infinity) - (b.offset_ms ?? Infinity));
}
