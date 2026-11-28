import { useState } from "react";
import type { CSSProperties } from "react";
import {
  probeStartRun,
  type DevHealth,
  type Fetched,
  type HealthStatus,
  type Results,
  type RunList,
} from "../api";

interface SystemGuidePanelProps {
  health: Fetched<HealthStatus> | null;
  devHealth: Fetched<DevHealth> | null;
  runs: Fetched<RunList> | null;
  results: Fetched<Results> | null;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

const AREAS = [
  {
    area: "A — Service, Deploy, Reducer & Dev UI",
    owner: "Praneeth (@PraneethUday)",
    folders: "sample_service/, deploy/, reducer/, simple_web_testing/",
    done: "4 shutdown modes, keep-alive Connection: close fix, kind manifests, bounded reducer, doom replay CLI + shared-clock CI fix, Obsidian Telemetry dev UI + manual feature switcher.",
  },
  {
    area: "B — Runner, Ledger & Replay Engine",
    owner: "Karthik (@JrGkOG, Lead)",
    folders: "runner/, tests/runner/",
    done: "Deterministic HTTP/1.1 traffic driver, dual rollout clocks (60 s guardrail), SQLite ledger, doom rehearse, doom watch, offline repair, kind_smoke CI.",
  },
  {
    area: "C — Flagsmith, Scoring & Export",
    owner: "Deepak (@deeepak-17)",
    folders: "flagsmith_integration/, experiments/, export/, scripts/",
    done: "Flagsmith 6.7.0 local adapter & stop gate, durable conversion outbox, C06 frozen protocol, doom compare CLI (PR #45).",
  },
  {
    area: "D — API, Doomsday UI & Packaging",
    owner: "Jayaram (@JSSriJayaram)",
    folders: "api/, web/, doom/, contracts/, docs/",
    done: "FastAPI v1 read-only API (:8000), Doomsday-themed UI (:5173), shared doom CLI + doom inspect, make demo-offline.",
  },
];

export default function SystemGuidePanel({
  health,
  devHealth,
  runs,
  results,
}: SystemGuidePanelProps) {
  const [probeResult, setProbeResult] = useState<Fetched<unknown> | null>(null);
  const [probing, setProbing] = useState(false);

  const handleProbePost = async () => {
    setProbing(true);
    const res = await probeStartRun();
    setProbeResult(res);
    setProbing(false);
  };

  return (
    <div className="ot-panel-stack">
      {/* 1. Plain-English Overview */}
      <section className="ot-card ot-card-surface1" aria-labelledby="guide-what-heading">
        <div className="ot-card-head" style={{ borderBlockEnd: 0, paddingBlockEnd: 0 }}>
          <div>
            <p className="ot-section-eyebrow">SYSTEM OVERVIEW &amp; DIAGNOSTICS</p>
            <h2 id="guide-what-heading" className="ot-page-title">
              How Dr Doom Works &amp; Live API Health
            </h2>
            <p className="ot-card-sub">
              Kubernetes Graceful Shutdown Experimentation · Flagsmith Feature Flags · Minimal
              Regression Replay
            </p>
          </div>
          <span className="ot-badge ot-badge-ok">ZERO SECRETS IN BROWSER</span>
        </div>

        <p style={{ margin: 0, color: "var(--text-secondary)", fontSize: "13px" }}>
          When Kubernetes rolls out a new pod version, the old container must stop cleanly without
          cutting off active HTTP/1.1 clients. <strong style={{ color: "var(--text-primary)" }}>Dr Doom</strong>{" "}
          lets Flagsmith pick the shutdown strategy at <code className="ot-code-inline">preStop</code>,
          counts saved, dropped, and unobserved requests truthfully, and reduces failures into minimal
          deterministic CI tests.
        </p>

        <div className="ot-glossary-grid">
          <div className="ot-glossary-item">
            <strong>Live Sandbox (:8001)</strong>
            <span>
              Runs Area A&apos;s real aiohttp service locally (~1 s time-scaled) so you can flip
              manual switches and verify HTTP 409 kill-switch blocking safely.
            </span>
          </div>
          <div className="ot-glossary-item">
            <strong>Shared API (:8000)</strong>
            <span>
              Read-only FastAPI v1 backend serving recorded kind rollouts and C06 experiment results
              to both this Obsidian Telemetry UI and the main UI.
            </span>
          </div>
          <div className="ot-glossary-item">
            <strong>CLI (`doom`)</strong>
            <span>
              Five developer commands: <code className="ot-code-inline">inspect</code>,{" "}
              <code className="ot-code-inline">rehearse</code>,{" "}
              <code className="ot-code-inline">compare</code>,{" "}
              <code className="ot-code-inline">replay</code>, and{" "}
              <code className="ot-code-inline">watch</code>.
            </span>
          </div>
          <div className="ot-glossary-item">
            <strong>Truthful Telemetry</strong>
            <span>
              Completed, Failed, and Unobserved are strictly separated; synthetic fixtures and
              sandbox runs are explicitly badged everywhere.
            </span>
          </div>
        </div>
      </section>

      {/* 2. Live API & Sandbox Diagnostics */}
      <section className="ot-card" aria-labelledby="api-health-heading">
        <div className="ot-card-head">
          <div>
            <p className="ot-section-eyebrow">PROXY &amp; CONTRACT HEALTH</p>
            <h2 id="api-health-heading" className="ot-card-title">
              Endpoint Telemetry (:8000 &amp; :8001)
            </h2>
            <p className="ot-card-sub">
              Vite proxy routes: /api &amp; /health &rarr; :8000 · /dev-api &rarr; :8001
            </p>
          </div>
          <button
            type="button"
            className="ot-btn ot-btn-secondary"
            disabled={probing}
            onClick={() => void handleProbePost()}
          >
            {probing ? "Probing..." : "Test POST /api/v1/runs (Expect 501)"}
          </button>
        </div>

        <div className="ot-table-wrapper" tabIndex={0} role="region" aria-label="Endpoint health">
          <table className="ot-table">
            <thead>
              <tr>
                <th scope="col">Endpoint</th>
                <th scope="col">Purpose</th>
                <th scope="col">Status</th>
                <th scope="col" className="num">
                  Latency
                </th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td style={colLabel("Endpoint")}>
                  <code className="ot-code-inline">GET /dev-api/health</code>
                </td>
                <td style={colLabel("Purpose")}>Local manual feature-switch sandbox (:8001)</td>
                <td style={colLabel("Status")}>
                  <span className={`ot-badge ${devHealth?.ok ? "ot-badge-ok" : "ot-badge-warn"}`}>
                    {devHealth?.ok ? "200 ONLINE" : "OFFLINE (PREVIEW)"}
                  </span>
                </td>
                <td className="num" style={colLabel("Latency")}>
                  {devHealth ? `${devHealth.latencyMs} ms` : "—"}
                </td>
              </tr>
              <tr>
                <td style={colLabel("Endpoint")}>
                  <code className="ot-code-inline">GET /health</code>
                </td>
                <td style={colLabel("Purpose")}>Shared FastAPI liveness (:8000)</td>
                <td style={colLabel("Status")}>
                  <span className={`ot-badge ${health?.ok ? "ot-badge-ok" : "ot-badge-fail"}`}>
                    {health?.ok ? "200 OK" : health ? health.error : "LOADING"}
                  </span>
                </td>
                <td className="num" style={colLabel("Latency")}>
                  {health ? `${health.latencyMs} ms` : "—"}
                </td>
              </tr>
              <tr>
                <td style={colLabel("Endpoint")}>
                  <code className="ot-code-inline">GET /api/v1/runs</code>
                </td>
                <td style={colLabel("Purpose")}>Recorded rollout run summaries (:8000)</td>
                <td style={colLabel("Status")}>
                  <span className={`ot-badge ${runs?.ok ? "ot-badge-ok" : "ot-badge-fail"}`}>
                    {runs?.ok
                      ? `200 OK (${runs.data.runs.length} runs)`
                      : runs
                        ? runs.error
                        : "LOADING"}
                  </span>
                </td>
                <td className="num" style={colLabel("Latency")}>
                  {runs ? `${runs.latencyMs} ms` : "—"}
                </td>
              </tr>
              <tr>
                <td style={colLabel("Endpoint")}>
                  <code className="ot-code-inline">GET /api/v1/results</code>
                </td>
                <td style={colLabel("Purpose")}>C06 experiment results payload (:8000)</td>
                <td style={colLabel("Status")}>
                  <span className={`ot-badge ${results?.ok ? "ot-badge-ok" : "ot-badge-fail"}`}>
                    {results?.ok
                      ? `200 OK (${results.data.protocol_version})`
                      : results
                        ? results.error
                        : "LOADING"}
                  </span>
                </td>
                <td className="num" style={colLabel("Latency")}>
                  {results ? `${results.latencyMs} ms` : "—"}
                </td>
              </tr>
              <tr>
                <td style={colLabel("Endpoint")}>
                  <code className="ot-code-inline">POST /api/v1/runs</code>
                </td>
                <td style={colLabel("Purpose")}>Read-only contract check (expects HTTP 501)</td>
                <td style={colLabel("Status")}>
                  {probeResult ? (
                    <span
                      className={`ot-badge ${
                        !probeResult.ok && probeResult.status === 501
                          ? "ot-badge-ok"
                          : "ot-badge-warn"
                      }`}
                    >
                      {!probeResult.ok
                        ? `HTTP ${probeResult.status ?? "ERR"} (${probeResult.error})`
                        : "200"}
                    </span>
                  ) : (
                    <span className="ot-badge">NOT TESTED</span>
                  )}
                </td>
                <td className="num" style={colLabel("Latency")}>
                  {probeResult ? `${probeResult.latencyMs} ms` : "—"}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* 3. Progressive Disclosures */}
      <details className="ot-disclosure">
        <summary>Team Ownership Matrix (Areas A–D)</summary>
        <div className="ot-disclosure-body">
          <div className="ot-table-wrapper" tabIndex={0} role="region" aria-label="Team areas">
            <table className="ot-table">
              <thead>
                <tr>
                  <th scope="col">Area</th>
                  <th scope="col">Owner</th>
                  <th scope="col">Folders</th>
                  <th scope="col">Implemented</th>
                </tr>
              </thead>
              <tbody>
                {AREAS.map((a) => (
                  <tr key={a.area}>
                    <td style={colLabel("Area")}>
                      <strong>{a.area}</strong>
                    </td>
                    <td style={colLabel("Owner")}>{a.owner}</td>
                    <td style={colLabel("Folders")}>
                      <code className="ot-code-inline">{a.folders}</code>
                    </td>
                    <td style={colLabel("Implemented")}>{a.done}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>

      <details className="ot-disclosure">
        <summary>Quick Local Commands (Copy-Paste)</summary>
        <div className="ot-disclosure-body">
          <pre className="ot-terminal">{`make api
make -C simple_web_testing simpleUI
make -C simple_web_testing test
make -C simple_web_testing build`}</pre>
        </div>
      </details>
    </div>
  );
}
