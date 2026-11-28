import type { CSSProperties } from "react";

const colLabel = (label: string): CSSProperties =>
  ({ "--col-label": `"${label}"` }) as CSSProperties;

export default function SystemGuidePanel() {
  return (
    <div className="nb-panel-inner">
      <div className="nb-alert nb-alert--info" role="note">
        <span>
          <strong>[DEVELOPMENT REFERENCE]</strong> This panel documents everything implemented across
          Dr Doom so far, what every metric means, and how to test each layer locally.
        </span>
      </div>

      {/* End-to-End Pipeline Explanation */}
      <article className="nb-card">
        <header>
          <h2>1. What Dr Doom Does (End-to-End Pipeline)</h2>
          <span className="nb-badge nb-badge--yellow">Kubernetes + Flagsmith + Replay CI</span>
        </header>
        <p style={{ marginTop: 0 }}>
          Dr Doom diagnoses why in-flight HTTP requests drop during Kubernetes rolling updates,
          compares graceful shutdown strategies via <strong>Flagsmith server-side flags evaluated at{" "}
          <code className="nb-code-inline">preStop</code></strong> (never at startup), shrinks real
          failing schedules with a bounded reducer, and replays the recorded failure in offline CI
          with <strong>zero Flagsmith keys</strong> to prove the winning strategy turns red to green.
        </p>
        <ol className="nb-list">
          <li>
            <strong>Deploy &amp; Probe (<code className="nb-code-inline">sample_service/</code> +{" "}
            <code className="nb-code-inline">deploy/</code>):</strong> 1 replica,{" "}
            <code className="nb-code-inline">maxSurge: 1</code>,{" "}
            <code className="nb-code-inline">maxUnavailable: 0</code>,{" "}
            <code className="nb-code-inline">terminationGracePeriodSeconds: 50</code> on local{" "}
            <code className="nb-code-inline">kind</code>. Traffic flows through the real ClusterIP
            Service.
          </li>
          <li>
            <strong>Shutdown-Time Flag Evaluation (<code className="nb-code-inline">flagsmith_integration/</code>):</strong>{" "}
            On <code className="nb-code-inline">GET /lifecycle/prestop</code>, the terminating pod
            evaluates <code className="nb-code-inline">shutdown_mode</code>,{" "}
            <code className="nb-code-inline">shutdown_sleep_seconds</code> (clamped 0–15 s), and{" "}
            <code className="nb-code-inline">shutdown_drain_seconds</code> (clamped 0–25 s) from the
            locally refreshed SDK cache (10 s refresh, no network call on the preStop path), then
            flushes exposure events within &le; 2 s on exit.
          </li>
          <li>
            <strong>Evidence &amp; Reconciliation (<code className="nb-code-inline">runner/</code>):</strong>{" "}
            Captures client request observations, EndpointSlice changes, pod status events, and old
            pod JSONL logs into SQLite and exports versioned{" "}
            <code className="nb-code-inline">RunRecord</code> JSON.
          </li>
          <li>
            <strong>Bounded Reduction &amp; Offline CI Replay (<code className="nb-code-inline">reducer/</code> +{" "}
            <code className="nb-code-inline">doom replay</code>):</strong> Shrinks failing schedules
            (max 5 candidates / 15 replays / 20 min) and runs 3&times;3 verification on{" "}
            <code className="nb-code-inline">kind</code> and GitHub Actions CI without cloud keys.
          </li>
          <li>
            <strong>Read-Only API &amp; Testing UIs (<code className="nb-code-inline">api/</code>,{" "}
            <code className="nb-code-inline">web/</code>, <code className="nb-code-inline">simple_web_testing/</code>):</strong>{" "}
            FastAPI serves <code className="nb-code-inline">/api/v1/runs</code> and{" "}
            <code className="nb-code-inline">/api/v1/results</code> strictly validated by Pydantic.
          </li>
        </ol>
      </article>

      {/* Four Shutdown Modes Table */}
      <article className="nb-card">
        <header>
          <h2>2. Four Shutdown Modes Implemented</h2>
          <span className="nb-badge nb-badge--lilac">3 Scored Lab Arms + 1 Demo Baseline</span>
        </header>
        <div
          tabIndex={0}
          role="region"
          aria-labelledby="modes-guide-caption"
          className="table-wrapper"
        >
          <table className="nb-table">
            <caption id="modes-guide-caption">
              Exact Kubernetes preStop, SIGTERM, keep-alive, and drain behavior per mode
            </caption>
            <thead>
              <tr>
                <th scope="col">Mode</th>
                <th scope="col">Role</th>
                <th scope="col">preStop Behavior</th>
                <th scope="col">SIGTERM &amp; Drain</th>
                <th scope="col">HTTP/1.1 Keep-Alive</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">none</th>
                <td style={colLabel("Role")}>
                  <span className="nb-badge nb-badge--warn">Demo Only (Never Scored)</span>
                </td>
                <td style={colLabel("preStop Behavior")}>No sleep (0 s)</td>
                <td style={colLabel("SIGTERM & Drain")}>Exits immediately; drops active requests</td>
                <td style={colLabel("HTTP/1.1 Keep-Alive")}>Not drained</td>
              </tr>
              <tr>
                <th scope="row">prestop_sleep</th>
                <td style={colLabel("Role")}>
                  <span className="nb-badge nb-badge--info">Lab Control (33.34%)</span>
                </td>
                <td style={colLabel("preStop Behavior")}>Sleeps 12 s while kube-proxy removes endpoint</td>
                <td style={colLabel("SIGTERM & Drain")}>Marks not-ready and exits; kills requests longer than remaining sleep</td>
                <td style={colLabel("HTTP/1.1 Keep-Alive")}>Default keep-alive (unmodified control)</td>
              </tr>
              <tr>
                <th scope="row">sleep_then_drain</th>
                <td style={colLabel("Role")}>
                  <span className="nb-badge nb-badge--ok">Lab Treatment (33.33%)</span>
                </td>
                <td style={colLabel("preStop Behavior")}>Sleeps 12 s while sending Connection: close</td>
                <td style={colLabel("SIGTERM & Drain")}>Stops accepting new work; drains in-flight up to 25 s budget</td>
                <td style={colLabel("HTTP/1.1 Keep-Alive")}>Sends Connection: close at preStop + closes idle sockets cleanly</td>
              </tr>
              <tr>
                <th scope="row">drain_then_exit</th>
                <td style={colLabel("Role")}>
                  <span className="nb-badge nb-badge--lilac">Lab Treatment (33.33%)</span>
                </td>
                <td style={colLabel("preStop Behavior")}>No preStop sleep (0 s)</td>
                <td style={colLabel("SIGTERM & Drain")}>Immediately stops accepting &amp; drains in-flight up to 25 s</td>
                <td style={colLabel("HTTP/1.1 Keep-Alive")}>Sends Connection: close + closes idle sockets (brief endpoint race window)</td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>

      {/* Team Implementation Map */}
      <article className="nb-card">
        <header>
          <h2>3. What Each Team Area Has Implemented</h2>
        </header>
        <div className="grid-2">
          <div className="spec-item">
            <dt>Area A — Praneeth (Service, Deploy, Reducer, Replay)</dt>
            <dd style={{ fontFamily: "var(--font-sans)", fontWeight: 500, marginTop: "0.4rem" }}>
              <ul className="nb-list">
                <li><code className="nb-code-inline">sample_service/</code>: aiohttp workload service, 4 modes, timing clamping, pooled keep-alive fix (85/85), JSONL lifecycle evidence.</li>
                <li><code className="nb-code-inline">deploy/</code>: pinned kind cluster setup, manifests, Docker image digest builder, runtime Secret sync from git-ignored <code className="nb-code-inline">.env</code>.</li>
                <li><code className="nb-code-inline">reducer/</code>: bounded reducer (5 candidates / 15 replays / 20 min), 6-request reduced YAML fixture, <code className="nb-code-inline">doom replay</code> CLI, and offline GitHub Actions CI proof (PR #41 merged).</li>
              </ul>
            </dd>
          </div>

          <div className="spec-item">
            <dt>Area B — Karthik (Runner, Evidence, CLI Commands)</dt>
            <dd style={{ fontFamily: "var(--font-sans)", fontWeight: 500, marginTop: "0.4rem" }}>
              <ul className="nb-list">
                <li><code className="nb-code-inline">runner/</code>: seeded <code className="nb-code-inline">short_api</code> / <code className="nb-code-inline">long_requests</code> planner, async httpx client, SQLite ledger, dual rollout clocks, 4-lane runner, <code className="nb-code-inline">runner.replay</code>, <code className="nb-code-inline">runner.offline_repair</code>.</li>
                <li><code className="nb-code-inline">runner/kind_service.py</code>: strict local-kind verification (<code className="nb-code-inline">local_kind_config</code>, HTTPS loopback kubeconfig).</li>
                <li>Merged <code className="nb-code-inline">doom rehearse</code> (#31) and <code className="nb-code-inline">doom watch</code> (#34).</li>
              </ul>
            </dd>
          </div>

          <div className="spec-item">
            <dt>Area C — Deepak (Flagsmith, Conversions, Protocol)</dt>
            <dd style={{ fontFamily: "var(--font-sans)", fontWeight: 500, marginTop: "0.4rem" }}>
              <ul className="nb-list">
                <li><code className="nb-code-inline">flagsmith_integration/adapter.py</code>: pinned <code className="nb-code-inline">flagsmith==6.7.0</code> local-evaluation adapter, 10 s refresh, staleness stop-gate, offline file mode, bounded 2 s exposure flush.</li>
                <li><code className="nb-code-inline">flagsmith_integration/conversions.py</code>: durable C05 conversion publisher outbox with deduplication.</li>
                <li><code className="nb-code-inline">experiments/PROTOCOL.md</code>: frozen C06 v1 experiment protocol (merged in PR #33).</li>
              </ul>
            </dd>
          </div>

          <div className="spec-item">
            <dt>Area D — Jayaram (Shared CLI, API, Web UI, Docs)</dt>
            <dd style={{ fontFamily: "var(--font-sans)", fontWeight: 500, marginTop: "0.4rem" }}>
              <ul className="nb-list">
                <li><code className="nb-code-inline">doom/</code>: shared <code className="nb-code-inline">doom</code> CLI dispatcher + read-only <code className="nb-code-inline">doom inspect</code> (#29).</li>
                <li><code className="nb-code-inline">api/</code>: strict FastAPI v1 read-only server over RunRecord JSON and C06 §7 Results JSON.</li>
                <li><code className="nb-code-inline">web/</code>: Doomsday themed dashboard (#30, #35, #40) + root <code className="nb-code-inline">Makefile</code> (<code className="nb-code-inline">make demo-offline</code> produces real RunRecord for UI, #39).</li>
              </ul>
            </dd>
          </div>
        </div>
      </article>

      {/* Metrics Glossary & Quick Commands */}
      <div className="grid-2">
        <article className="nb-card">
          <header>
            <h3>4. Metric Definitions &amp; Truthfulness Rules</h3>
          </header>
          <ul className="nb-list">
            <li>
              <strong>Completed vs Failed vs Unobserved:</strong> Every scheduled request has one of
              three mutually exclusive outcomes. Unobserved requests (null send/finish timestamps or
              unmatched pod identity) are <em>never</em> counted as passes or confirmed failures.
            </li>
            <li>
              <strong>Two Rollout Clocks (B06):</strong> Deployment completion is recorded
              separately from the <strong>Primary Guardrail Clock</strong> (patch ack &rarr; all old
              pod UIDs gone AND replacement Ready). C06 requires an arm&apos;s over-60 s rate &le;
              control + 5 pp.
            </li>
            <li>
              <strong>C06 Decision Qualification (§5):</strong> Requires Flagsmith win probability
              &ge; 95%, lift interval entirely &gt; 0, no SRM warning, and guardrail &le; control + 5
              pp. If both treatments qualify, ledger pairwise comparison picks the winner or defaults
              to <code className="nb-code-inline">sleep_then_drain</code>.
            </li>
            <li>
              <strong>Synthetic Labeling:</strong> Fixtures carry{" "}
              <code className="nb-code-inline">synthetic: true</code> and are explicitly badged on
              every tab so illustrative data is never mistaken for measured results.
            </li>
          </ul>
        </article>

        <article className="nb-card">
          <header>
            <h3>5. Quick Local Commands</h3>
          </header>
          <pre className="nb-pre">{`# 1. Generate a real offline kind RunRecord (no Flagsmith key)
make demo-offline

# 2. Start the shared FastAPI v1 backend on :8000
make api

# 3. Start this Neo-Brutalist Simple Testing UI on :5174
make -C simple_web_testing simpleUI

# 4. Run unit tests & production build for Simple Testing UI
make -C simple_web_testing test
make -C simple_web_testing build

# 5. Shared Dr Doom CLI commands
.venv/bin/python -m doom --help
.venv/bin/python -m doom inspect --help
.venv/bin/python -m doom rehearse --help
.venv/bin/python -m doom replay --help
.venv/bin/python -m doom watch --help`}</pre>
        </article>
      </div>
    </div>
  );
}
