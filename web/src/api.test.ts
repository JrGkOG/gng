import { afterEach, describe, expect, it, vi } from "vitest";
import fixture from "../../runner/fixtures/run-record.example.json";
import syntheticResultsFixture from "../../contracts/fixtures/results.synthetic.json";
import {
  aggregateRunsTelemetry,
  buildTimeline,
  computeRolloutClocks,
  computeRunMetrics,
  conversionRate,
  describeRunVerdict,
  excludedTotal,
  formatLiftInterval,
  formatModeName,
  formatModeShortName,
  formatMs,
  formatPct,
  formatProfileName,
  getHealth,
  getResults,
  getRun,
  getRuns,
  pickBestStrategySummary,
  probeStartRun,
  requestDurationMs,
  summarizeRunsByStrategy,
  timeline,
  type Arm,
  type Results,
  type RunRecord,
  type RunSummary,
} from "./api";

describe("timeline", () => {
  it("orders pod and request events and keeps unobserved requests last", () => {
    const run = structuredClone(fixture) as unknown as RunRecord;
    run.requests.push({
      ...run.requests[0],
      request_id: "lost",
      sent_offset_ms: null,
      accepted_offset_ms: null,
      finished_offset_ms: null,
      outcome: "unobserved",
      http_status: null,
      error_kind: "no_response",
    });
    const rows = timeline(run);
    expect(rows.map((r) => r.offset_ms)).toEqual([1005, 1110, 1400, 13200, null]);
    expect(rows.at(-1)).toMatchObject({ kind: "missing" });
  });
});

describe("Obsidian Telemetry helpers & v1 contracts", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("parses runner/fixtures/run-record.example.json cleanly and keeps unobserved separate", () => {
    const record = structuredClone(fixture) as unknown as RunRecord;
    const metrics = computeRunMetrics(record);
    const clocks = computeRolloutClocks(record.rollout);
    expect(record.schema_version).toBe(1);
    expect(record.synthetic).toBe(true);
    expect(metrics.scheduled).toBe(record.requests.length);
    expect(metrics.completed + metrics.failed + metrics.unobserved).toBe(metrics.scheduled);
    expect(clocks.guardrailOver60s).toBe(false);
    expect(buildTimeline(record).length).toBe(record.pod_events.length + record.requests.length);
    expect(requestDurationMs(record.requests[0])).toBeGreaterThanOrEqual(0);
    expect(describeRunVerdict(record).headline.length).toBeGreaterThan(0);
  });

  it("parses contracts/fixtures/results.synthetic.json and computes C06 stats honestly", () => {
    const payload = syntheticResultsFixture as unknown as Results;
    expect(payload.protocol_version).toBe("c06-v1");
    expect(payload.synthetic).toBe(true);
    expect(payload.environments.length).toBe(2);

    const arm: Arm = payload.environments[0].arms[1];
    expect(excludedTotal(arm)).toBe(1);
    expect(conversionRate(arm)).toBeCloseTo(10 / 11);
    expect(formatPct(null)).toBe("not reported");
    expect(formatMs(null)).toBe("N/A");
    expect(formatLiftInterval(arm.native.lift_interval)).toBe("[20.0%, 70.0%]");
  });

  it("formats plain-English strategy/profile names and ranks best overall strategy", () => {
    expect(formatModeName("none")).toBe("Immediate Exit");
    expect(formatModeName("prestop_sleep")).toBe("Pre-Stop Sleep Only");
    expect(formatModeName("drain_then_exit")).toBe("Immediate Graceful Drain");
    expect(formatModeName("sleep_then_drain")).toBe("Coordinated Sleep & Drain");
    expect(formatModeShortName("sleep_then_drain")).toBe("Sleep & Drain");
    expect(formatProfileName("long_requests")).toBe("Long-Running Requests");
    expect(formatProfileName("short_api")).toBe("Short API Calls");

    const runs: RunSummary[] = [
      {
        run_id: "measured-none",
        state: "completed",
        profile: "long_requests",
        synthetic: false,
        assigned_mode: "none",
        requests_total: 24,
        requests_completed: 6,
        requests_failed: 18,
        requests_unobserved: 0,
      },
      {
        run_id: "measured-sleep-drain",
        state: "completed",
        profile: "long_requests",
        synthetic: false,
        assigned_mode: "sleep_then_drain",
        requests_total: 24,
        requests_completed: 24,
        requests_failed: 0,
        requests_unobserved: 0,
      },
    ];

    const agg = aggregateRunsTelemetry(runs);
    expect(agg.totalRuns).toBe(2);
    expect(agg.zeroDropRuns).toBe(1);
    expect(agg.worstDropRun?.run_id).toBe("measured-none");

    const ranked = summarizeRunsByStrategy(runs);
    expect(ranked.map((r) => r.mode)).toEqual(["sleep_then_drain", "none"]);

    const best = pickBestStrategySummary(runs);
    expect(best?.mode).toBe("sleep_then_drain");
    expect(best?.zeroDropRate).toBe(1);
    expect(best?.totalFailed).toBe(0);
  });

  it("reads /health, /api/v1/runs, /api/v1/runs/:id, /api/v1/results, and verifies POST 501", async () => {
    const fetchMock = vi.fn(async (input: string | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/health") return new Response(JSON.stringify({ status: "ok" }), { status: 200 });
      if (url === "/api/v1/runs" && init?.method === "POST") {
        return new Response(
          JSON.stringify({ schema_version: 1, error: "start_not_wired", detail: "start_not_wired" }),
          { status: 501 },
        );
      }
      if (url === "/api/v1/runs") {
        return new Response(JSON.stringify({ schema_version: 1, runs: [] }), { status: 200 });
      }
      if (url.startsWith("/api/v1/runs/")) {
        return new Response(JSON.stringify(fixture), { status: 200 });
      }
      if (url === "/api/v1/results") {
        return new Response(JSON.stringify(syntheticResultsFixture), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    expect((await getHealth()).ok).toBe(true);
    expect((await getRuns()).ok).toBe(true);
    expect((await getRun("example-run")).ok).toBe(true);
    expect((await getResults()).ok).toBe(true);

    const post = await probeStartRun();
    expect(post.ok).toBe(false);
    if (!post.ok) {
      expect(post.status).toBe(501);
      expect(post.error).toBe("start_not_wired");
    }
  });
});
