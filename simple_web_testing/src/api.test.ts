import { afterEach, describe, expect, it, vi } from "vitest";
import exampleRunFixture from "../../runner/fixtures/run-record.example.json";
import syntheticResultsFixture from "../../contracts/fixtures/results.synthetic.json";
import {
  buildTimeline,
  computeRolloutClocks,
  computeRunMetrics,
  conversionRate,
  excludedTotal,
  formatLiftInterval,
  formatMs,
  formatPct,
  getHealth,
  getResults,
  getRun,
  getRuns,
  probeStartRun,
  requestDurationMs,
  type ArmResult,
  type Results,
  type RunRecord,
} from "./api";

const sampleRun: RunRecord = {
  schema_version: 1,
  synthetic: false,
  run_id: "offline-test-001",
  state: "completed",
  profile: "long_requests",
  seed: 108,
  client_settings: {
    http_version: "1.1",
    concurrency: 8,
    max_connections: 8,
    max_keepalive_connections: 0,
    timeout_ms: 45000,
  },
  assignment: {
    identity: "sim-long_requests-offline-test-001",
    assigned_mode: "sleep_then_drain",
  },
  requests: [
    {
      request_id: "req-0001",
      offered_offset_ms: 0,
      planned_duration_ms: 300,
      sent_offset_ms: 10,
      accepted_offset_ms: 15,
      finished_offset_ms: 320,
      outcome: "completed",
      http_status: 200,
      error_kind: null,
      pod_uid: "old-pod-1",
    },
    {
      request_id: "req-0002",
      offered_offset_ms: 500,
      planned_duration_ms: 5000,
      sent_offset_ms: 505,
      accepted_offset_ms: null,
      finished_offset_ms: 2500,
      outcome: "failed",
      http_status: null,
      error_kind: "connection_reset",
      pod_uid: "old-pod-1",
    },
    {
      request_id: "req-0003",
      offered_offset_ms: 900,
      planned_duration_ms: 400,
      sent_offset_ms: null,
      accepted_offset_ms: null,
      finished_offset_ms: null,
      outcome: "unobserved",
      http_status: null,
      error_kind: "response_not_observed",
      pod_uid: null,
    },
    {
      request_id: "req-0004",
      offered_offset_ms: 1200,
      planned_duration_ms: 600,
      sent_offset_ms: 1210,
      accepted_offset_ms: 1220,
      finished_offset_ms: 1820,
      outcome: "completed",
      http_status: 200,
      error_kind: null,
      pod_uid: "new-pod-1",
    },
  ],
  pod_events: [
    {
      pod_uid: "old-pod-1",
      kind: "shutdown_mode_applied",
      offset_ms: 1110,
      applied_mode: "sleep_then_drain",
    },
    {
      pod_uid: "new-pod-1",
      kind: "ready",
      offset_ms: 2100,
      applied_mode: null,
    },
    {
      pod_uid: "old-pod-1",
      kind: "deleted",
      offset_ms: 14105,
      applied_mode: null,
    },
  ],
  rollout: {
    old_pod_uids: ["old-pod-1"],
    planned_offset_ms: 1100,
    patch_ack_offset_ms: 1105,
    deployment_complete_offset_ms: 2205,
    guardrail_complete_offset_ms: 14105,
  },
  errors: [],
  exclusions: ["offline_preset"],
  artifacts: ["recipe.yaml"],
};

describe("computeRolloutClocks", () => {
  it("computes deployment and primary guardrail clocks truthfully", () => {
    const clocks = computeRolloutClocks(sampleRun.rollout);
    expect(clocks.deploymentDurationMs).toBe(1100);
    expect(clocks.guardrailDurationMs).toBe(13000);
    expect(clocks.guardrailOver60s).toBe(false);
  });

  it("flags guardrail durations over 60 seconds and handles null rollouts", () => {
    const over = computeRolloutClocks({
      old_pod_uids: ["p1"],
      planned_offset_ms: 1000,
      patch_ack_offset_ms: 1000,
      deployment_complete_offset_ms: 4000,
      guardrail_complete_offset_ms: 62500,
    });
    expect(over.guardrailDurationMs).toBe(61500);
    expect(over.guardrailOver60s).toBe(true);

    const missing = computeRolloutClocks(null);
    expect(missing.guardrailDurationMs).toBeNull();
    expect(missing.guardrailOver60s).toBeNull();
  });
});

describe("computeRunMetrics", () => {
  it("keeps completed, failed, and unobserved strictly separate and computes latency stats", () => {
    const m = computeRunMetrics(sampleRun);
    expect(m.scheduled).toBe(4);
    expect(m.completed).toBe(2);
    expect(m.failed).toBe(1);
    expect(m.unobserved).toBe(1);
    expect(m.completionRate).toBe(0.5);
    expect(m.failureRate).toBe(0.25);
    expect(m.appliedModes).toEqual(["sleep_then_drain"]);
    expect(m.modeMatchesAssigned).toBe(true);
    expect(m.errorKinds).toEqual({
      connection_reset: 1,
      response_not_observed: 1,
    });
    // Completed request durations: req-0001 (310 ms) and req-0004 (610 ms)
    expect(m.latency).toEqual({
      observedCount: 2,
      minMs: 310,
      medianMs: 310,
      p95Ms: 610,
      maxMs: 610,
    });
  });

  it("detects assigned vs applied mode mismatch", () => {
    const mismatched: RunRecord = {
      ...sampleRun,
      pod_events: [
        {
          pod_uid: "old-pod-1",
          kind: "shutdown_mode_applied",
          offset_ms: 1110,
          applied_mode: "prestop_sleep",
        },
      ],
    };
    const m = computeRunMetrics(mismatched);
    expect(m.appliedModes).toEqual(["prestop_sleep"]);
    expect(m.modeMatchesAssigned).toBe(false);
  });

  it("returns null duration for unobserved requests", () => {
    expect(requestDurationMs(sampleRun.requests[2])).toBeNull();
    expect(requestDurationMs(sampleRun.requests[0])).toBe(310);
  });
});

describe("buildTimeline", () => {
  it("orders pod and observed request events chronologically and places unobserved last", () => {
    const rows = buildTimeline(sampleRun);
    expect(rows.map((r) => r.offsetMs)).toEqual([10, 505, 1110, 1210, 2100, 14105, null]);
    expect(rows.at(-1)?.category).toBe("unobserved");
    expect(rows.at(-1)?.badge).toBe("UNOBS");
  });
});

describe("C06 arm helpers & formatters", () => {
  const arm: ArmResult = {
    mode: "sleep_then_drain",
    role: "treatment",
    valid_runs: 20,
    conversions: 19,
    excluded: {
      fallback: 1,
      timing_warning: 0,
      mode_mismatch: 1,
      evidence: 2,
      delivery: 0,
    },
    native: {
      win_probability_vs_control: 0.975,
      lift_interval: [0.12, 0.45],
    },
    guardrail_over_60s_rate: 0.05,
  };

  it("sums all 5 exclusion categories and calculates zero-drop conversion rate", () => {
    expect(excludedTotal(arm)).toBe(4);
    expect(conversionRate(arm)).toBe(0.95);
    expect(conversionRate({ ...arm, valid_runs: 0, conversions: 0 })).toBeNull();
  });

  it("formats null values honestly without fabricating numbers", () => {
    expect(formatMs(null)).toBe("N/A");
    expect(formatMs(500)).toBe("500 ms");
    expect(formatMs(13000)).toBe("13.00 s (13000 ms)");
    expect(formatPct(null)).toBe("not reported");
    expect(formatPct(0.975)).toBe("97.5%");
    expect(formatLiftInterval(null)).toBe("not reported");
    expect(formatLiftInterval([0.12, 0.45])).toBe("[12.0%, 45.0%]");
  });
});

describe("Repository v1 contract fixtures", () => {
  it("parses runner/fixtures/run-record.example.json cleanly", () => {
    const record = exampleRunFixture as RunRecord;
    const metrics = computeRunMetrics(record);
    expect(record.schema_version).toBe(1);
    expect(record.synthetic).toBe(true);
    expect(metrics.scheduled).toBe(record.requests.length);
    expect(metrics.completed + metrics.failed + metrics.unobserved).toBe(metrics.scheduled);
  });

  it("parses contracts/fixtures/results.synthetic.json cleanly", () => {
    const payload = syntheticResultsFixture as unknown as Results;
    expect(payload.protocol_version).toBe("c06-v1");
    expect(payload.synthetic).toBe(true);
    expect(payload.environments.length).toBe(2);
    const labLong = payload.environments[0];
    expect(labLong.arms.length).toBe(3);
    expect(excludedTotal(labLong.arms[0])).toBe(1);
    expect(conversionRate(labLong.arms[1])).toBeCloseTo(10 / 11);
  });
});

describe("FastAPI v1 client helpers", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("handles /health, /api/v1/runs, /api/v1/runs/:id, /api/v1/results, and 501 POST probe", async () => {
    const fetchMock = vi.fn(async (input: string | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/health") {
        return new Response(JSON.stringify({ status: "ok" }), { status: 200 });
      }
      if (url === "/api/v1/runs" && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            schema_version: 1,
            error: "start_not_wired",
            detail: "start_not_wired",
          }),
          { status: 501 },
        );
      }
      if (url === "/api/v1/runs") {
        return new Response(JSON.stringify({ schema_version: 1, runs: [] }), { status: 200 });
      }
      if (url === "/api/v1/runs/offline-test-001") {
        return new Response(JSON.stringify(sampleRun), { status: 200 });
      }
      if (url === "/api/v1/results") {
        return new Response(JSON.stringify(syntheticResultsFixture), { status: 200 });
      }
      return new Response(
        JSON.stringify({ schema_version: 1, error: "not_found", detail: "not_found" }),
        { status: 404 },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const h = await getHealth();
    expect(h.ok).toBe(true);
    if (h.ok) expect(h.data.status).toBe("ok");

    const runs = await getRuns();
    expect(runs.ok).toBe(true);

    const run = await getRun("offline-test-001");
    expect(run.ok).toBe(true);
    if (run.ok) expect(run.data.run_id).toBe("offline-test-001");

    const res = await getResults();
    expect(res.ok).toBe(true);
    if (res.ok) expect(res.data.environments.length).toBe(2);

    const post = await probeStartRun();
    expect(post.ok).toBe(false);
    if (!post.ok) {
      expect(post.status).toBe(501);
      expect(post.error).toBe("start_not_wired");
    }
  });
});
