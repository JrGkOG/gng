import { useState } from "react";
import type { CSSProperties } from "react";
import {
  probeStartRun,
  type Fetched,
  type HealthStatus,
  type Results,
  type RunList,
} from "../api";

interface SystemGuidePanelProps {
  health: Fetched<HealthStatus> | null;
  runs: Fetched<RunList> | null;
  results: Fetched<Results> | null;
  onBackToRuns: () => void;
}

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

const AREAS = [
  {
    area: "Area A — Service, Deploy & Reducer",
    owner: "Praneeth (@PraneethUday)",
    folders: "sample_service/, deploy/, reducer/, tests/service/, tests/reducer/",
    summary:
      "4 shutdown modes, HTTP/1.1 Connection: close keep-alive drain, kind manifests, bounded reducer, and doom replay CLI.",
  },
  {
    area: "Area B — Runner, Ledger & Replay Engine",
    owner: "Karthik (@JrGkOG, Lead)",
    folders: "runner/, tests/runner/",
    summary:
      "Deterministic HTTP/1.1 traffic driver, dual rollout clocks (60 s guardrail), SQLite ledger, doom rehearse, doom watch, and CI kind smoke.",
  },
  {
    area: "Area C — Flagsmith, Scoring & Export",
    owner: "Deepak (@deeepak-17)",
    folders: "flagsmith_integration/, experiments/, export/, scripts/",
    summary:
      "Flagsmith local SDK adapter & kill switch, durable conversion outbox, C06 protocol scoring, and doom compare CLI.",
  },
  {
    area: "Area D — API, Main Web UI & Packaging",
    owner: "Jayaram (@JSSriJayaram)",
    folders: "api/, web/, doom/, contracts/, docs/",
    summary:
      "Read-only FastAPI v1 backend (:8000), Obsidian Telemetry web UI (:5173), shared doom CLI, contracts, and make demo-offline.",
  },
];

export default function SystemGuidePanel({
  health,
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
            <code className="ot-code-inline">:8000</code>) · strictly read-only evidence viewer ·
            zero Flagsmith secrets in browser.
          </p>
        </div>

        <div className="ot-page-actions">
          <button
            type="button"
            className="ot-btn"
            disabled={probing}
            onClick={() => void handleProbePost()}
          >
            {probing ? "Probing..." : "Verify POST /api/v1/runs (501)"}
          </button>
        </div>
      </div>

      <section className="ot-card" aria-labelledby="api-health-heading">
        <div className="ot-card-head">
          <div>
            <h2 id="api-health-heading" className="ot-card-title">
              FastAPI v1 Endpoint Health &amp; Read-Only Contract
            </h2>
            <p className="ot-card-sub">
              Verifies liveness, recorded run evidence, C06 experiment results, and the intentional
              HTTP 501 write guard on <code className="ot-code-inline">POST /api/v1/runs</code>.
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
                  <code className="ot-code-inline">GET /health</code>
                </td>
                <td style={colLabel("Purpose")}>FastAPI v1 liveness check (:8000)</td>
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
                <td style={colLabel("Purpose")}>Read-only contract guard (expects HTTP 501)</td>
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
                  <th scope="col">Scope</th>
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
                    <td style={colLabel("Scope")}>{a.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>

      <details className="ot-disclosure" open>
        <summary>Standard Project Commands</summary>
        <div className="ot-disclosure-body">
          <pre className="ot-terminal">{`make demo-offline
make api
make web
make test`}</pre>
        </div>
      </details>
    </div>
  );
}
