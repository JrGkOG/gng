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
    done: "4 shutdown modes, keep-alive Connection: close fix, kind manifests, bounded reducer, doom replay CLI + shared-clock CI fix, Neo-Brutalist simple UI + manual feature switcher.",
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
    <div className="nb-panel-inner">
      {/* 1. What Dr Doom Does */}
      <section className="nb-card" aria-labelledby="guide-what-heading">
        <div className="nb-card-head">
          <div>
            <h2 id="guide-what-heading" className="nb-card-title">
              What Is Dr Doom? (In Plain English)
            </h2>
            <p className="nb-card-sub">
              Kubernetes Graceful Shutdown Experimentation + Flagsmith Feature Flags + Regression
              Replay
            </p>
          </div>
          <span className="nb-badge nb-badge-ok">NO SECRETS IN BROWSER</span>
        </div>

        <p style={{ margin: 0 }}>
          When Kubernetes rolls out a new version of an app, it kills the old container. If the old
          container exits too early, users with active HTTP requests see sudden errors.{" "}
          <strong>Dr Doom</strong> lets Flagsmith decide how the old pod shuts down at{" "}
          <code className="nb-code-inline">preStop</code>, counts every saved vs dropped request
          truthfully, and shrinks failures into small reproducible CI tests.
        </p>

        <div className="nb-glossary-grid">
          <div className="nb-glossary-item">
            <strong>Live Sandbox (:8001)</strong>
            <span>
              Runs Area A&apos;s real aiohttp service locally in ~1 s so you can flip manual
              switches and test all 4 modes safely.
            </span>
          </div>
          <div className="nb-glossary-item">
            <strong>Shared API (:8000)</strong>
            <span>
              Read-only FastAPI backend serving recorded kind rollouts and C06 experiment results to
              both this UI and the main Doomsday UI.
            </span>
          </div>
          <div className="nb-glossary-item">
            <strong>CLI (`doom`)</strong>
            <span>
              Five developer commands: inspect, rehearse, compare, replay, and watch.
            </span>
          </div>
          <div className="nb-glossary-item">
            <strong>Truthful Metrics</strong>
            <span>
              Completed, Failed, and Unobserved are always kept apart; synthetic &amp; sandbox runs
              are always explicitly tagged.
            </span>
          </div>
        </div>
      </section>

      {/* 2. Live API & Sandbox Diagnostics */}
      <section className="nb-card" aria-labelledby="api-health-heading">
        <div className="nb-card-head">
          <div>
            <h2 id="api-health-heading" className="nb-card-title">
              Live API &amp; Switch Sandbox Health
            </h2>
            <p className="nb-card-sub">
              Proxy: /api &amp; /health &rarr; :8000 · /dev-api &rarr; :8001
            </p>
          </div>
          <button
            type="button"
            className="nb-btn"
            disabled={probing}
            onClick={() => void handleProbePost()}
          >
            {probing ? "Testing..." : "Test POST /api/v1/runs (Expect 501)"}
          </button>
        </div>

        <div className="table-wrapper" tabIndex={0} role="region" aria-label="Endpoint health table">
          <table className="nb-table">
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
                  <code className="nb-code-inline">GET /dev-api/health</code>
                </td>
                <td style={colLabel("Purpose")}>Local manual feature-switch sandbox (:8001)</td>
                <td style={colLabel("Status")}>
                  <span className={`nb-badge ${devHealth?.ok ? "nb-badge-ok" : "nb-badge-warn"}`}>
                    {devHealth?.ok ? "200 ONLINE" : "OFFLINE (PREVIEW)"}
                  </span>
                </td>
                <td className="num" style={colLabel("Latency")}>
                  {devHealth ? `${devHealth.latencyMs} ms` : "—"}
                </td>
              </tr>
              <tr>
                <td style={colLabel("Endpoint")}>
                  <code className="nb-code-inline">GET /health</code>
                </td>
                <td style={colLabel("Purpose")}>Shared FastAPI liveness (:8000)</td>
                <td style={colLabel("Status")}>
                  <span className={`nb-badge ${health?.ok ? "nb-badge-ok" : "nb-badge-fail"}`}>
                    {health?.ok ? "200 OK" : health ? health.error : "LOADING"}
                  </span>
                </td>
                <td className="num" style={colLabel("Latency")}>
                  {health ? `${health.latencyMs} ms` : "—"}
                </td>
              </tr>
              <tr>
                <td style={colLabel("Endpoint")}>
                  <code className="nb-code-inline">GET /api/v1/runs</code>
                </td>
                <td style={colLabel("Purpose")}>Recorded rollout run summaries (:8000)</td>
                <td style={colLabel("Status")}>
                  <span className={`nb-badge ${runs?.ok ? "nb-badge-ok" : "nb-badge-fail"}`}>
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
                  <code className="nb-code-inline">GET /api/v1/results</code>
                </td>
                <td style={colLabel("Purpose")}>C06 experiment results payload (:8000)</td>
                <td style={colLabel("Status")}>
                  <span className={`nb-badge ${results?.ok ? "nb-badge-ok" : "nb-badge-fail"}`}>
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
                  <code className="nb-code-inline">POST /api/v1/runs</code>
                </td>
                <td style={colLabel("Purpose")}>Read-only contract check (expects 501)</td>
                <td style={colLabel("Status")}>
                  {probeResult ? (
                    <span
                      className={`nb-badge ${
                        !probeResult.ok && probeResult.status === 501
                          ? "nb-badge-ok"
                          : "nb-badge-warn"
                      }`}
                    >
                      {!probeResult.ok
                        ? `HTTP ${probeResult.status ?? "ERR"} (${probeResult.error})`
                        : "200"}
                    </span>
                  ) : (
                    <span className="nb-badge">NOT TESTED</span>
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

      {/* 3. Progressive Disclosures: Team Ownership & Commands */}
      <details className="nb-disclosure">
        <summary>Team Areas (A–D) &amp; What Each Owner Built</summary>
        <div className="nb-disclosure-body">
          <div className="table-wrapper" tabIndex={0} role="region" aria-label="Team areas">
            <table className="nb-table">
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
                      <code className="nb-code-inline">{a.folders}</code>
                    </td>
                    <td style={colLabel("Implemented")}>{a.done}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>

      <details className="nb-disclosure">
        <summary>Quick Local Commands (Copy-Paste)</summary>
        <div className="nb-disclosure-body">
          <pre className="nb-pre">{`make api
make -C simple_web_testing simpleUI
make -C simple_web_testing test
make -C simple_web_testing build`}</pre>
        </div>
      </details>
    </div>
  );
}
