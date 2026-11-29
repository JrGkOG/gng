import { afterEach, describe, expect, it, vi } from "vitest";
import exampleRunFixture from "../../runner/fixtures/run-record.example.json";
import syntheticResultsFixture from "../../contracts/fixtures/results.synthetic.json";
import {
  MODE_GUIDE,
  SYNTHETIC_LOAD_PRESETS,
  aggregateRunsTelemetry,
  buildTimeline,
  computeRolloutClocks,
  computeRunMetrics,
  conversionRate,
  describeRunVerdict,
  evaluateSandboxProfile,
  excludedTotal,
  formatLiftInterval,
  formatModeName,
  formatModeShortName,
  formatMs,
  formatPct,
  formatProfileName,
  getDevHealth,
  getHealth,
  getManualFlags,
  getResults,
  getRun,
  getRuns,
  pickBestStrategySummary,
  probeStartRun,
  requestDurationMs,
  summarizeRunsByStrategy,
  triggerCompareAll,
  triggerKindRehearse,
  triggerSandboxRun,
  triggerSimulateBatch,
  updateManualFlags,
  type ArmResult,
  type Results,
  type RunRecord,
  type RunSummary,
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

  it("handles /dev-api manual switches, 409 kill-switch block, and plain-English verdicts", async () => {
    expect(Object.keys(MODE_GUIDE)).toEqual([
      "none",
      "prestop_sleep",
      "drain_then_exit",
      "sleep_then_drain",
    ]);

    const droppedVerdict = describeRunVerdict(sampleRun);
    expect(droppedVerdict.tone).toBe("fail");
    expect(droppedVerdict.headline).toContain("1 OF 4 REQUESTS DROPPED");

    const allSaved: RunRecord = {
      ...sampleRun,
      requests: sampleRun.requests.slice(0, 1),
    };
    const okVerdict = describeRunVerdict(allSaved);
    expect(okVerdict.tone).toBe("ok");
    expect(okVerdict.headline).toBe("ALL 1 OF 1 REQUESTS SAVED");

    const fetchMock = vi.fn(async (input: string | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/dev-api/health") {
        return new Response(
          JSON.stringify({
            status: "ok",
            sandbox_mode: "local_http_time_scaled",
            time_scale: 0.05,
            flagsmith_keys_used: false,
          }),
          { status: 200 },
        );
      }
      if (url === "/dev-api/flags" && !init?.method) {
        return new Response(
          JSON.stringify({
            rehearsals_enabled: true,
            shutdown_mode: "sleep_then_drain",
            prestop_sleep_seconds: 12,
            drain_timeout_seconds: 25,
            profile: "long_requests",
            revision: 1,
            updated_at: "2026-11-28T00:00:00Z",
          }),
          { status: 200 },
        );
      }
      if (url === "/dev-api/flags" && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            rehearsals_enabled: false,
            shutdown_mode: "none",
            prestop_sleep_seconds: 12,
            drain_timeout_seconds: 25,
            profile: "long_requests",
            revision: 2,
            updated_at: "2026-11-28T00:00:05Z",
          }),
          { status: 200 },
        );
      }
      if (url === "/dev-api/run" || url === "/dev-api/compare-all") {
        return new Response(
          JSON.stringify({
            error: "gate_disabled",
            detail: "rehearsals_enabled is OFF",
          }),
          { status: 409 },
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const dh = await getDevHealth();
    expect(dh.ok).toBe(true);

    const initialFlags = await getManualFlags();
    expect(initialFlags.ok).toBe(true);

    const updated = await updateManualFlags({ rehearsals_enabled: false, shutdown_mode: "none" });
    expect(updated.ok).toBe(true);
    if (updated.ok) {
      expect(updated.data.rehearsals_enabled).toBe(false);
      expect(updated.data.revision).toBe(2);
    }

    const blockedRun = await triggerSandboxRun(108);
    expect(blockedRun.ok).toBe(false);
    if (!blockedRun.ok) {
      expect(blockedRun.status).toBe(409);
      expect(blockedRun.error).toContain("gate_disabled");
    }

    const blockedCmp = await triggerCompareAll(108);
    expect(blockedCmp.ok).toBe(false);
    if (!blockedCmp.ok) expect(blockedCmp.status).toBe(409);
  });

  it("aggregates runs telemetry truthfully without conflating failed and unobserved", () => {
    const empty = aggregateRunsTelemetry([]);
    expect(empty.totalRuns).toBe(0);
    expect(empty.zeroDropRate).toBeNull();
    expect(empty.requestSurvivalRate).toBeNull();
    expect(empty.worstDropRun).toBeNull();

    const agg = aggregateRunsTelemetry([
      {
        run_id: "clean-1",
        state: "completed",
        profile: "long_requests",
        synthetic: false,
        assigned_mode: "sleep_then_drain",
        requests_total: 8,
        requests_completed: 8,
        requests_failed: 0,
        requests_unobserved: 0,
      },
      {
        run_id: "drop-1",
        state: "completed",
        profile: "long_requests",
        synthetic: false,
        assigned_mode: "none",
        requests_total: 8,
        requests_completed: 4,
        requests_failed: 3,
        requests_unobserved: 1,
      },
    ]);
    expect(agg.totalRuns).toBe(2);
    expect(agg.zeroDropRuns).toBe(1);
    expect(agg.zeroDropRate).toBe(0.5);
    expect(agg.totalCompleted).toBe(12);
    expect(agg.totalFailed).toBe(3);
    expect(agg.totalUnobserved).toBe(1);
    expect(agg.requestSurvivalRate).toBe(0.75);
    expect(agg.worstDropRun?.run_id).toBe("drop-1");
    expect(agg.worstDropRun?.requests_failed).toBe(3);
  });

  it("exposes synthetic user load presets and supports POST /dev-api/simulate-batch", async () => {
    expect(SYNTHETIC_LOAD_PRESETS.length).toBeGreaterThanOrEqual(4);
    expect(SYNTHETIC_LOAD_PRESETS.every((p) => p.synthetic_users >= 4 && p.synthetic_users <= 100)).toBe(true);
    expect(SYNTHETIC_LOAD_PRESETS.every((p) => p.concurrency >= 1 && p.concurrency <= 64)).toBe(true);

    const fetchMock = vi.fn(async (input: string | URL, init?: RequestInit) => {
      if (String(input) === "/dev-api/simulate-batch" && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            batch_id: "b1234567",
            synthetic: true,
            flags: {
              rehearsals_enabled: true,
              shutdown_mode: "sleep_then_drain",
              prestop_sleep_seconds: 12,
              drain_timeout_seconds: 25,
              profile: "long_requests",
              synthetic_users: 24,
              concurrency: 24,
              slow_request_pct: 25,
              revision: 3,
              updated_at: "2026-11-29T00:00:00Z",
            },
            time_scale: 0.05,
            identity_count: 6,
            arms: {
              sleep_then_drain: {
                identities: 2,
                zero_drop_runs: 2,
                requests_total: 48,
                requests_completed: 48,
                requests_failed: 0,
                requests_unobserved: 0,
                survival_rate: 1,
              },
            },
            runs: [],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await triggerSimulateBatch(6, 900001);
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.data.synthetic).toBe(true);
      expect(res.data.identity_count).toBe(6);
      expect(res.data.arms.sleep_then_drain.zero_drop_runs).toBe(2);
    }
  });

  it("formats strategy/profile display names without underscores and ranks best overall strategy", () => {
    expect(formatModeName("none")).toBe("Immediate Exit");
    expect(formatModeName("prestop_sleep")).toBe("Pre-Stop Sleep Only");
    expect(formatModeName("drain_then_exit")).toBe("Immediate Graceful Drain");
    expect(formatModeName("sleep_then_drain")).toBe("Coordinated Sleep & Drain");
    expect(formatModeShortName("sleep_then_drain")).toBe("Sleep & Drain");
    expect(formatProfileName("long_requests")).toBe("Long-Running Requests");
    expect(formatProfileName("short_api")).toBe("Short API Calls");

    const runs: RunSummary[] = [
      {
        run_id: "r-none",
        state: "completed",
        profile: "long_requests",
        synthetic: true,
        assigned_mode: "none",
        requests_total: 24,
        requests_completed: 6,
        requests_failed: 18,
        requests_unobserved: 0,
      },
      {
        run_id: "r-sleep-1",
        state: "completed",
        profile: "long_requests",
        synthetic: true,
        assigned_mode: "sleep_then_drain",
        requests_total: 24,
        requests_completed: 24,
        requests_failed: 0,
        requests_unobserved: 0,
      },
      {
        run_id: "r-sleep-2",
        state: "completed",
        profile: "short_api",
        synthetic: true,
        assigned_mode: "sleep_then_drain",
        requests_total: 24,
        requests_completed: 24,
        requests_failed: 0,
        requests_unobserved: 0,
      },
      {
        run_id: "r-drain",
        state: "completed",
        profile: "long_requests",
        synthetic: true,
        assigned_mode: "drain_then_exit",
        requests_total: 24,
        requests_completed: 20,
        requests_failed: 4,
        requests_unobserved: 0,
      },
    ];

    const ranked = summarizeRunsByStrategy(runs);
    expect(ranked.map((r) => r.mode)).toEqual(["sleep_then_drain", "drain_then_exit", "none"]);

    const best = pickBestStrategySummary(runs);
    expect(best?.mode).toBe("sleep_then_drain");
    expect(best?.label).toBe("Coordinated Sleep & Drain");
    expect(best?.zeroDropRate).toBe(1);
    expect(best?.requestSurvivalRate).toBe(1);
    expect(best?.totalFailed).toBe(0);

    // evaluateSandboxProfile requires minRunsPerArm (default 2) per arm before selecting a winner.
    const notReady = evaluateSandboxProfile(runs, "short_api", 2);
    expect(notReady.ready).toBe(false);
    expect(notReady.winnerMode).toBeNull();

    const fullShortRuns: RunSummary[] = [
      ...["prestop_sleep", "sleep_then_drain", "drain_then_exit"].flatMap((mode, idx) => [
        {
          run_id: `short-${mode}-1`,
          state: "completed" as const,
          profile: "short_api",
          synthetic: true,
          assigned_mode: mode,
          requests_total: 24,
          requests_completed: idx === 2 ? 22 : 24,
          requests_failed: idx === 2 ? 2 : 0,
          requests_unobserved: 0,
        },
        {
          run_id: `short-${mode}-2`,
          state: "completed" as const,
          profile: "short_api",
          synthetic: true,
          assigned_mode: mode,
          requests_total: 24,
          requests_completed: idx === 2 ? 21 : 24,
          requests_failed: idx === 2 ? 3 : 0,
          requests_unobserved: 0,
        },
      ]),
    ];
    const shortReady = evaluateSandboxProfile(fullShortRuns, "short_api", 2);
    expect(shortReady.ready).toBe(true);
    expect(shortReady.winnerMode).toBe("sleep_then_drain");
    expect(shortReady.tiedCleanModes).toEqual(["prestop_sleep", "sleep_then_drain"]);
  });

  it("triggers POST /dev-api/kind-rehearse for real kind rollouts synced to main web UI", async () => {
    const fetchMock = vi.fn(async (input: string | URL, init?: RequestInit) => {
      if (String(input) === "/dev-api/kind-rehearse" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body).toEqual({ mode: "sleep_then_drain", profile: "long_requests", seed: 12 });
        return new Response(
          JSON.stringify({
            verdict: "pass",
            exit_code: 0,
            mode: "sleep_then_drain",
            profile: "long_requests",
            seed: 12,
            out_dir: "artifacts/demo/rehearse-sleep-then-drain-abc",
            published_path: "artifacts/demo/runs/run-record-offline-test-001.json",
            summary: {
              run_id: "offline-test-001",
              state: "completed",
              profile: "long_requests",
              synthetic: false,
              assigned_mode: "sleep_then_drain",
              requests_total: 4,
              requests_completed: 4,
              requests_failed: 0,
              requests_unobserved: 0,
            },
            record: sampleRun,
            stdout: "PASS (offline preset)",
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await triggerKindRehearse({
      mode: "sleep_then_drain",
      profile: "long_requests",
      seed: 12,
    });
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.data.verdict).toBe("pass");
      expect(res.data.summary.synthetic).toBe(false);
      expect(res.data.published_path).toContain("artifacts/demo/runs/");
    }
  });
});
