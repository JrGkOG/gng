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
  onBackToRuns: () => void;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

const AREAS = [
  {
    area: "Area A — Service, Deploy, Reducer & Dev UI",
    owner: "Praneeth (@PraneethUday)",
    folders: "sample_service/, deploy/, reducer/, simple_web_testing/",
    done: "4 shutdown modes, keep-alive Connection: close fix, kind manifests, bounded reducer, doom replay CLI + shared-clock CI fix, Obsidian Telemetry dev UI + manual feature switcher.",
  },
  {
    area: "Area B — Runner, Ledger & Replay Engine",
    owner: "Karthik (@JrGkOG, Lead)",
    folders: "runner/, tests/runner/",
    done: "Deterministic HTTP/1.1 traffic driver, dual rollout clocks (60 s guardrail), SQLite ledger, doom rehearse, doom watch, offline repair, kind_smoke CI.",
  },
  {
    area: "Area C — Flagsmith, Scoring & Export",
    owner: "Deepak (@deeepak-17)",
    folders: "flagsmith_integration/, experiments/, export/, scripts/",
    done: "Flagsmith 6.7.0 local adapter & stop gate, durable conversion outbox, C06 frozen protocol, doom compare CLI.",
  },
  {
    area: "Area D — API, Doomsday UI & Packaging",
    owner: "Jayaram (@JSSriJayaram)",
    folders: "api/, web/, doom/, contracts/, docs/",
    done: "FastAPI v1 read-only API (:8000), Doomsday UI (:5173), shared doom CLI + doom inspect, make demo-offline.",
  },
];

export default function SystemGuidePanel({
  health,
  devHealth,
  runs,
  results,
  onBackToRuns,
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
    <div className="ot-view">
      {/* Page Header */}
      <div className="ot-page-header">
        <div className="ot-page-header-left">
          <nav className="ot-breadcrumbs" aria-label="Breadcrumbs">
            <ol>
              <li>
                <a
                  href="#runs"
                  onClick={(e) => {
                    e.preventDefault();
                    onBackToRuns();
                  }}
                >
                  Dr Doom
                </a>
              </li>
              <li>
                <a href="#system" aria-current="page" onClick={(e) => e.preventDefault()}>
                  System &amp; API
                </a>
              </li>
            </ol>
          </nav>
          <h1 className="ot-page-title">System Diagnostics &amp; API Health</h1>
          <p className="ot-page-sub">
            Live proxy connectivity (<code className="ot-code-inline">/api</code> &rarr;{" "}
            <code className="ot-code-inline">:8000</code>,{" "}
            <code className="ot-code-inline">/dev-api</code> &rarr;{" "}
            <code className="ot-code-inline">:8001</code>) · zero Flagsmith secrets in browser.
          </p>
        </div>

        <div className="ot-page-actions">
          <button
            type="button"
            className="ot-btn"
            disabled={probing}
            onClick={() => void handleProbePost()}
          >
            {probing ? "Probing..." : "Test POST /api/v1/runs (501)"}
          </button>
        </div>
      </div>

      {/* Live Endpoint Diagnostics Table */}
      <section className="ot-card" aria-labelledby="api-health-heading">
        <div className="ot-card-head">
          <div>
            <h2 id="api-health-heading" className="ot-card-title">
              Endpoint Health &amp; Contract Status
            </h2>
            <p className="ot-card-sub">
              Checks both the local manual-switch sandbox (:8001) and the shared read-only FastAPI
              v1 backend (:8000).
            </p>
          </div>
          <span className="ot-badge ot-badge-ok">no keys in browser</span>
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
                    {devHealth?.ok ? "200 Online" : "Offline (Preview)"}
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
                    {health?.ok ? "200 OK" : health ? health.error : "Loading"}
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
                        : "Loading"}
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
                        : "Loading"}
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
                    <span className="ot-badge">Not tested</span>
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

      {/* Architecture Summary + Collapsible Matrix & CLI */}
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

      <details className="ot-disclosure" open>
        <summary>Local Development Commands</summary>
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
