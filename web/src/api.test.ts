import { describe, expect, it } from "vitest";
import { timeline, type RunRecord } from "./api";
import fixture from "../../runner/fixtures/run-record.example.json";

describe("timeline", () => {
  it("orders pod and request events and keeps unobserved requests last", () => {
    const run = structuredClone(fixture) as unknown as RunRecord;
    run.requests.push({ ...run.requests[0], request_id: "lost", sent_offset_ms: null, accepted_offset_ms: null,
      finished_offset_ms: null, outcome: "unobserved", http_status: null, error_kind: "no_response" });
    const rows = timeline(run);
    expect(rows.map((r) => r.offset_ms)).toEqual([1005, 1110, 1400, 13200, null]);
    expect(rows.at(-1)).toMatchObject({ kind: "missing" });
  });
});
