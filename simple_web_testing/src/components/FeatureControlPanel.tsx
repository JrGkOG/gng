import { useEffect, useId, useState } from "react";
import type { CSSProperties, FormEvent } from "react";
import {
  MODE_GUIDE,
  describeRunVerdict,
  triggerCompareAll,
  triggerSandboxRun,
  updateManualFlags,
  type DevHealth,
  type Fetched,
  type ManualFlagState,
  type ProfileName,
  type RunRecord,
  type SandboxComparisonRow,
  type ShutdownModeName,
} from "../api";

interface FeatureControlPanelProps {
  devHealth: Fetched<DevHealth> | null;
  flags: ManualFlagState;
  onFlagsChanged: (next: ManualFlagState) => void;
  onSandboxRunCreated: (record: RunRecord) => void;
  onInspectRun: (runId: string) => void;
}

const MODE_ORDER: ShutdownModeName[] = [
  "none",
  "prestop_sleep",
  "drain_then_exit",
  "sleep_then_drain",
];

function supportsNativeSwitch(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof HTMLInputElement !== "undefined" &&
    "switch" in HTMLInputElement.prototype
  );
}

const sliderStyle = (min: number, max: number, value: number): CSSProperties =>
  ({
    "--attr-min": String(min),
    "--attr-max": String(max),
    "--control-value": String(value),
  }) as CSSProperties;

export default function FeatureControlPanel({
  devHealth,
  flags,
  onFlagsChanged,
  onSandboxRunCreated,
  onInspectRun,
}: FeatureControlPanelProps) {
  const formHeadingId = useId();
  const killSwitchId = useId();
  const killHelpId = useId();
  const sleepId = useId();
  const sleepHelpId = useId();
  const drainId = useId();
  const drainHelpId = useId();

  const [nativeSwitch, setNativeSwitch] = useState(true);
  const [busyAction, setBusyAction] = useState<"single" | "compare" | null>(null);
  const [statusBanner, setStatusBanner] = useState<{
    tone: "ok" | "fail" | "warn" | "info";
    text: string;
  } | null>(null);
  const [lastRun, setLastRun] = useState<RunRecord | null>(null);
  const [comparisonRows, setComparisonRows] = useState<SandboxComparisonRow[]>([]);

  useEffect(() => {
    setNativeSwitch(supportsNativeSwitch());
  }, []);

  const bridgeOnline = devHealth?.ok === true;
  const activeGuide = MODE_GUIDE[flags.shutdown_mode];

  const applyPatch = async (
    patch: Partial<
      Pick<
        ManualFlagState,
        | "rehearsals_enabled"
        | "shutdown_mode"
        | "prestop_sleep_seconds"
        | "drain_timeout_seconds"
        | "profile"
      >
    >,
  ) => {
    const optimistic: ManualFlagState = {
      ...flags,
      ...patch,
      revision: flags.revision + 1,
      updated_at: new Date().toISOString(),
    };
    onFlagsChanged(optimistic);

    if (!bridgeOnline) {
      setStatusBanner({
        tone: "info",
        text: "Switch updated in preview mode. Run `make -C simple_web_testing simpleUI` to execute live HTTP/1.1 rollout tests.",
      });
      return;
    }

    const res = await updateManualFlags(patch);
    if (res.ok) {
      onFlagsChanged(res.data);
      setStatusBanner({
        tone: res.data.rehearsals_enabled ? "info" : "warn",
        text: res.data.rehearsals_enabled
          ? `Flag state saved (rev ${res.data.revision}): mode=${res.data.shutdown_mode}, sleep=${res.data.prestop_sleep_seconds}s, drain=${res.data.drain_timeout_seconds}s.`
          : `Kill switch flipped OFF (rev ${res.data.revision}): new rollouts are blocked with HTTP 409 until switched back ON.`,
      });
    } else {
      setStatusBanner({ tone: "fail", text: `Could not update switch: ${res.error}` });
    }
  };

  const handleRunSingle = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!bridgeOnline) {
      setStatusBanner({
        tone: "warn",
        text: "Local sandbox bridge (:8001) is offline. Start it via `make -C simple_web_testing simpleUI` to run live rollout tests.",
      });
      return;
    }
    setBusyAction("single");
    setStatusBanner({
      tone: "info",
      text: `Executing local HTTP/1.1 rollout under ${flags.shutdown_mode} (${flags.profile})...`,
    });
    const res = await triggerSandboxRun(108);
    setBusyAction(null);
    if (res.ok) {
      onFlagsChanged(res.data.flags);
      setLastRun(res.data.record);
      onSandboxRunCreated(res.data.record);
      const s = res.data.summary;
      setStatusBanner({
        tone: s.requests_failed === 0 && s.requests_unobserved === 0 ? "ok" : "fail",
        text: `Live rollout complete (${s.assigned_mode}): ${s.requests_completed}/${s.requests_total} saved, ${s.requests_failed} dropped, ${s.requests_unobserved} unobserved.`,
      });
    } else if (res.status === 409) {
      setStatusBanner({
        tone: "warn",
        text: `BLOCKED BY KILL SWITCH (HTTP 409): ${res.error}`,
      });
    } else {
      setStatusBanner({
        tone: "fail",
        text: `Live rollout failed (${res.status ?? "offline"}): ${res.error}`,
      });
    }
  };

  const handleCompareAll = async () => {
    if (!bridgeOnline) {
      setStatusBanner({
        tone: "warn",
        text: "Local sandbox bridge (:8001) is offline. Start it via `make -C simple_web_testing simpleUI` to compare all 4 modes live.",
      });
      return;
    }
    setBusyAction("compare");
    setStatusBanner({
      tone: "info",
      text: `Running all 4 shutdown strategies live against the exact same ${flags.profile} workload (~4 seconds)...`,
    });
    const res = await triggerCompareAll(108);
    setBusyAction(null);
    if (res.ok) {
      onFlagsChanged(res.data.flags);
      setComparisonRows(res.data.comparisons);
      const latest = res.data.comparisons[res.data.comparisons.length - 1]?.record ?? null;
      setLastRun(latest);
      res.data.comparisons.forEach((row) => onSandboxRunCreated(row.record));
      const safest = res.data.comparisons.find((c) => c.mode === "sleep_then_drain")?.summary;
      const broken = res.data.comparisons.find((c) => c.mode === "none")?.summary;
      setStatusBanner({
        tone: "ok",
        text: `4-mode comparison finished: none dropped ${broken?.requests_failed ?? 0}/${broken?.requests_total ?? 0}, while sleep_then_drain saved ${safest?.requests_completed ?? 0}/${safest?.requests_total ?? 0}.`,
      });
    } else if (res.status === 409) {
      setStatusBanner({
        tone: "warn",
        text: `BLOCKED BY KILL SWITCH (HTTP 409): ${res.error}`,
      });
    } else {
      setStatusBanner({
        tone: "fail",
        text: `4-mode comparison failed (${res.status ?? "offline"}): ${res.error}`,
      });
    }
  };

  const lastVerdict = lastRun ? describeRunVerdict(lastRun) : null;

  return (
    <div className="ot-panel-stack">
      {/* Page Header */}
      <div className="ot-card ot-card-surface1">
        <div className="ot-card-head" style={{ borderBlockEnd: 0, paddingBlockEnd: 0 }}>
          <div>
            <p className="ot-section-eyebrow">INTERACTIVE CHAOS CONTROL · LOCAL DEV SANDBOX</p>
            <h2 className="ot-page-title">Manual Feature-Flag Switchboard</h2>
            <p className="ot-card-sub">
              Flip shutdown flags manually, run real local HTTP/1.1 rollouts in ~1 second, and see
              immediately which strategy drops active requests vs saves 100%.
            </p>
          </div>
          <span className={`ot-badge ${bridgeOnline ? "ot-badge-ok" : "ot-badge-warn"}`}>
            {bridgeOnline ? `SANDBOX :8001 LIVE · REV ${flags.revision}` : "PREVIEW ONLY"}
          </span>
        </div>

        {/* Plain-English 3-Step Explainer */}
        <div className="ot-story-grid" aria-label="How Dr Doom works in three steps">
          <article className="ot-story-step">
            <div className="ot-story-step-head">
              <span className="ot-story-num" aria-hidden="true">
                1
              </span>
              <h3>A Pod Gets Replaced</h3>
            </div>
            <p>
              During a Kubernetes rollout, the old container must shut down while real HTTP/1.1
              requests are still in flight.
            </p>
          </article>
          <article className="ot-story-step">
            <div className="ot-story-step-head">
              <span className="ot-story-num" aria-hidden="true">
                2
              </span>
              <h3>Flip the Strategy Switch</h3>
            </div>
            <p>
              Toggle <code className="ot-code-inline">rehearsals_enabled</code> or choose any of the
              4 <code className="ot-code-inline">shutdown_mode</code> flags below — zero Flagsmith
              keys needed.
            </p>
          </article>
          <article className="ot-story-step">
            <div className="ot-story-step-head">
              <span className="ot-story-num" aria-hidden="true">
                3
              </span>
              <h3>Inspect Saved vs Dropped</h3>
            </div>
            <p>
              Compare all 4 strategies side-by-side or drill into any run&apos;s pod timeline and
              per-request glyph trace.
            </p>
          </article>
        </div>
      </div>

      {!bridgeOnline && (
        <div className="ot-alert" role="note">
          <span>
            <strong>[PREVIEW MODE]</strong> The local sandbox bridge (
            <code className="ot-code-inline">:8001</code>) is offline. Run{" "}
            <code className="ot-code-inline">make -C simple_web_testing simpleUI</code> to execute
            real HTTP/1.1 rollouts when you flip switches.
          </span>
        </div>
      )}

      {/* Main Feature-Flag Control Form */}
      <section className="ot-card" aria-labelledby={formHeadingId}>
        <div className="ot-card-head">
          <div>
            <h2 id={formHeadingId} className="ot-card-title">
              Feature Flags &amp; Shutdown Timing Controls
            </h2>
            <p className="ot-card-sub">
              Runs Area A&apos;s real aiohttp service locally (time-scaled{" "}
              {devHealth?.ok ? `${devHealth.data.time_scale}x` : "0.05x"}) · zero Flagsmith secrets
              in browser
            </p>
          </div>
          <span className="ot-badge ot-badge-cyan">NO CLOUD KEYS</span>
        </div>

        <form
          className="ot-form"
          action="/dev-api/run"
          method="POST"
          aria-labelledby={formHeadingId}
          onSubmit={handleRunSingle}
        >
          {/* Kill Switch: rehearsals_enabled */}
          <div className={`ot-killswitch-row ${flags.rehearsals_enabled ? "" : "is-off"}`}>
            <div>
              <label htmlFor={killSwitchId} className="ot-switch-label">
                <input
                  id={killSwitchId}
                  name="rehearsals_enabled"
                  type="checkbox"
                  checked={flags.rehearsals_enabled}
                  onChange={(e) => void applyPatch({ rehearsals_enabled: e.target.checked })}
                  aria-describedby={killHelpId}
                  role={nativeSwitch ? undefined : "switch"}
                  className={nativeSwitch ? undefined : "ot-switch-fallback"}
                  {...({ switch: "" } as Record<string, string>)}
                />
                <span>
                  Kill Switch: <code className="ot-code-inline">rehearsals_enabled</code>
                </span>
              </label>
              <p id={killHelpId} className="ot-hint" style={{ marginBlockStart: "0.3rem" }}>
                {flags.rehearsals_enabled
                  ? "ON — New rollout tests are allowed. Flip OFF to verify the stop gate refuses new runs with HTTP 409."
                  : "OFF — Stop gate is active! Triggering any rollout returns HTTP 409 gate_disabled until flipped back ON."}
              </p>
            </div>
            <span
              className={`ot-badge ${flags.rehearsals_enabled ? "ot-badge-ok" : "ot-badge-fail"}`}
            >
              {flags.rehearsals_enabled ? "ON · ALLOWED" : "OFF · BLOCKED (409)"}
            </span>
          </div>

          {/* 1. Shutdown Mode 4-Way Switch */}
          <fieldset className="ot-fieldset">
            <legend className="ot-legend">
              1. Shutdown Strategy Flag (shutdown_mode)
            </legend>
            <div className="ot-mode-grid">
              {MODE_ORDER.map((modeId) => {
                const info = MODE_GUIDE[modeId];
                const selected = flags.shutdown_mode === modeId;
                const radioId = `mode-radio-${modeId}`;
                return (
                  <label
                    key={modeId}
                    htmlFor={radioId}
                    className={`ot-mode-option tone-${info.tone} ${selected ? "is-selected" : ""}`}
                  >
                    <input
                      id={radioId}
                      type="radio"
                      name="shutdown_mode"
                      value={modeId}
                      checked={selected}
                      onChange={() => void applyPatch({ shutdown_mode: modeId })}
                      className="visually-hidden"
                    />
                    <div className="ot-mode-option-head">
                      <span className="ot-radio-dot">{info.label}</span>
                      <span className={`ot-badge ot-badge-${info.tone}`}>{info.riskTag}</span>
                    </div>
                    <p className="ot-mode-desc">{info.plainEnglish}</p>
                    <p className="ot-mode-impact">
                      <strong>Users see:</strong> {info.whatHappensToUsers}
                    </p>
                  </label>
                );
              })}
            </div>
          </fieldset>

          {/* 2. Workload Profile Switch */}
          <fieldset className="ot-fieldset">
            <legend className="ot-legend">2. Simulated Workload Profile</legend>
            <div className="ot-radio-inline">
              {(
                [
                  {
                    id: "long_requests" as ProfileName,
                    title: "Long Requests (2–20 s jobs)",
                    badge: "HIGH CONTRAST",
                    desc: "Shows the clearest difference: slow requests drop under none & prestop_sleep, but finish cleanly under sleep_then_drain.",
                  },
                  {
                    id: "short_api" as ProfileName,
                    title: "Short API Calls (150–450 ms)",
                    badge: "FAST JSON",
                    desc: "Fast API bursts: none & drain_then_exit risk late-arrival resets while prestop_sleep & sleep_then_drain stay clean.",
                  },
                ] as const
              ).map((item) => {
                const selected = flags.profile === item.id;
                const radioId = `profile-radio-${item.id}`;
                return (
                  <label
                    key={item.id}
                    htmlFor={radioId}
                    className={`ot-mode-option tone-info ${selected ? "is-selected" : ""}`}
                  >
                    <input
                      id={radioId}
                      type="radio"
                      name="profile"
                      value={item.id}
                      checked={selected}
                      onChange={() => void applyPatch({ profile: item.id })}
                      className="visually-hidden"
                    />
                    <div className="ot-mode-option-head">
                      <span className="ot-radio-dot">{item.title}</span>
                      <span className="ot-badge ot-badge-cyan">{item.badge}</span>
                    </div>
                    <p className="ot-mode-impact">{item.desc}</p>
                  </label>
                );
              })}
            </div>
          </fieldset>

          {/* 3. Timing Sliders */}
          <fieldset className="ot-fieldset">
            <legend className="ot-legend">3. Tune Graceful Shutdown Timers</legend>
            <div className="ot-slider-grid">
              <div className="ot-slider-field">
                <div className="ot-slider-head">
                  <label htmlFor={sleepId}>PreStop Sleep Window (0–15 s)</label>
                  <span className="ot-slider-value">{flags.prestop_sleep_seconds} s</span>
                </div>
                <input
                  id={sleepId}
                  name="prestop_sleep_seconds"
                  type="range"
                  min={0}
                  max={15}
                  step={1}
                  value={flags.prestop_sleep_seconds}
                  disabled={!activeGuide.usesSleep}
                  aria-valuetext={`${flags.prestop_sleep_seconds} seconds`}
                  aria-describedby={sleepHelpId}
                  className="ot-slider"
                  style={sliderStyle(0, 15, flags.prestop_sleep_seconds)}
                  onChange={(e) =>
                    void applyPatch({ prestop_sleep_seconds: Number(e.target.value) })
                  }
                />
                <p id={sleepHelpId} className="ot-hint">
                  {activeGuide.usesSleep
                    ? "Holds pod alive during endpoint deregistration so kube-proxy stops routing new requests."
                    : `Inactive under ${flags.shutdown_mode} (select prestop_sleep or sleep_then_drain).`}
                </p>
              </div>

              <div className="ot-slider-field">
                <div className="ot-slider-head">
                  <label htmlFor={drainId}>Graceful Drain Timeout (0–25 s)</label>
                  <span className="ot-slider-value">{flags.drain_timeout_seconds} s</span>
                </div>
                <input
                  id={drainId}
                  name="drain_timeout_seconds"
                  type="range"
                  min={0}
                  max={25}
                  step={1}
                  value={flags.drain_timeout_seconds}
                  disabled={!activeGuide.usesDrain}
                  aria-valuetext={`${flags.drain_timeout_seconds} seconds`}
                  aria-describedby={drainHelpId}
                  className="ot-slider"
                  style={sliderStyle(0, 25, flags.drain_timeout_seconds)}
                  onChange={(e) =>
                    void applyPatch({ drain_timeout_seconds: Number(e.target.value) })
                  }
                />
                <p id={drainHelpId} className="ot-hint">
                  {activeGuide.usesDrain
                    ? "Max window after SIGTERM to send Connection: close and finish in-flight requests."
                    : `Inactive under ${flags.shutdown_mode} (select drain_then_exit or sleep_then_drain).`}
                </p>
              </div>
            </div>
          </fieldset>

          {/* 4-Phase Pipeline Preview */}
          <div>
            <p className="ot-label-sm" style={{ marginBlockEnd: "0.45rem" }}>
              EXECUTION PIPELINE PREVIEW FOR CURRENT SWITCH STATE
            </p>
            <div className="ot-step-strip">
              <div className="ot-step-box is-active">
                <strong>Phase 1 · Traffic</strong>
                <span>
                  {flags.profile === "long_requests"
                    ? "8 concurrent jobs (up to 20 s)"
                    : "12 rapid API calls (150–450 ms)"}
                </span>
              </div>
              <div className={`ot-step-box ${activeGuide.usesSleep ? "is-active" : "is-skipped"}`}>
                <strong>Phase 2 · PreStop Sleep</strong>
                <span>
                  {activeGuide.usesSleep
                    ? `Sleeps ${flags.prestop_sleep_seconds} s before SIGTERM`
                    : "Skipped (0 s propagation wait)"}
                </span>
              </div>
              <div className={`ot-step-box ${activeGuide.usesDrain ? "is-active" : "is-skipped"}`}>
                <strong>Phase 3 · Connection Drain</strong>
                <span>
                  {activeGuide.usesDrain
                    ? `Drains active work (up to ${flags.drain_timeout_seconds} s)`
                    : "Skipped (hard-exits on SIGTERM)"}
                </span>
              </div>
              <div className="ot-step-box">
                <strong>Phase 4 · Expected Risk</strong>
                <span>{activeGuide.riskTag}</span>
              </div>
            </div>
          </div>

          {/* Primary & Secondary Action Buttons */}
          <div className="ot-action-row">
            <button
              type="submit"
              className="ot-btn ot-btn-primary ot-btn-lg"
              disabled={busyAction !== null}
            >
              {busyAction === "single"
                ? "Executing Live Rollout..."
                : `Run Live Rollout (${flags.shutdown_mode})`}
            </button>
            <button
              type="button"
              className="ot-btn ot-btn-secondary ot-btn-lg"
              disabled={busyAction !== null}
              onClick={() => void handleCompareAll()}
            >
              {busyAction === "compare"
                ? "Comparing All 4 Modes..."
                : "Compare All 4 Modes Side-by-Side"}
            </button>
          </div>

          {statusBanner && (
            <div role="status" aria-live="polite" className={`ot-alert tone-${statusBanner.tone}`}>
              <span>
                <strong>[{statusBanner.tone.toUpperCase()}]</strong> {statusBanner.text}
              </span>
            </div>
          )}
        </form>
      </section>

      {/* Latest Live Run Verdict */}
      {lastRun && lastVerdict && (
        <section className={`ot-verdict-banner tone-${lastVerdict.tone}`} aria-live="polite">
          <div>
            <p className="ot-verdict-title">{lastVerdict.headline}</p>
            <p className="ot-verdict-detail">
              {lastVerdict.detail} · Sandbox Run{" "}
              <code className="ot-code-inline">{lastRun.run_id}</code>
            </p>
          </div>
          <button
            type="button"
            className="ot-btn ot-btn-secondary"
            onClick={() => onInspectRun(lastRun.run_id)}
          >
            View Timeline &amp; Trace &rarr;
          </button>
        </section>
      )}

      {/* Side-by-Side 4-Mode Comparison Grid */}
      {comparisonRows.length > 0 && (
        <section className="ot-card" aria-labelledby="compare-all-heading">
          <div className="ot-card-head">
            <div>
              <p className="ot-section-eyebrow">LIVE LOCAL HTTP/1.1 BENCHMARK</p>
              <h2 id="compare-all-heading" className="ot-card-title">
                4-Mode Comparison ({flags.profile})
              </h2>
              <p className="ot-card-sub">
                Identical workload replayed against all 4 strategies on Area A&apos;s real aiohttp
                service
              </p>
            </div>
            <span className="ot-badge ot-badge-warn">LOCAL DEV SANDBOX · SIMULATED TRAFFIC</span>
          </div>

          <div className="ot-compare-grid">
            {comparisonRows.map((row) => {
              const s = row.summary;
              const okPct =
                s.requests_total > 0 ? Math.round((s.requests_completed / s.requests_total) * 100) : 0;
              const failPct =
                s.requests_total > 0 ? Math.round((s.requests_failed / s.requests_total) * 100) : 0;
              const unobsPct = Math.max(0, 100 - okPct - failPct);
              const zeroDrops = s.requests_failed === 0 && s.requests_unobserved === 0;
              const guide = MODE_GUIDE[row.mode];

              return (
                <article
                  key={row.mode}
                  className={`ot-strategy-card ${zeroDrops ? "tone-ok" : "tone-fail"}`}
                >
                  <div className="ot-mode-option-head">
                    <strong className="mono" style={{ fontSize: "13px" }}>
                      {row.mode}
                    </strong>
                    <span className={`ot-badge ${zeroDrops ? "ot-badge-ok" : "ot-badge-fail"}`}>
                      {zeroDrops ? "0 DROPPED" : `${s.requests_failed} DROPPED`}
                    </span>
                  </div>

                  <div className="ot-kpi-value-row">
                    <span
                      className="ot-kpi-value"
                      style={{
                        fontSize: "24px",
                        color: zeroDrops ? "var(--emerald)" : "var(--crimson-bright)",
                      }}
                    >
                      {okPct}%
                    </span>
                    <span className="ot-kpi-delta">
                      {s.requests_completed}/{s.requests_total} saved
                    </span>
                  </div>

                  <div
                    className="ot-stacked-bar"
                    role="img"
                    aria-label={`${s.requests_completed} saved, ${s.requests_failed} dropped, ${s.requests_unobserved} unobserved`}
                  >
                    <div className="ot-bar-seg-ok" style={{ inlineSize: `${okPct}%` }} />
                    <div className="ot-bar-seg-fail" style={{ inlineSize: `${failPct}%` }} />
                    <div className="ot-bar-seg-warn" style={{ inlineSize: `${unobsPct}%` }} />
                  </div>

                  <p className="ot-hint">
                    Saved <strong>{s.requests_completed}</strong> · Dropped{" "}
                    <strong>{s.requests_failed}</strong> · Unknown{" "}
                    <strong>{s.requests_unobserved}</strong>
                  </p>
                  <p className="ot-hint" style={{ fontSize: "11.5px" }}>
                    {guide.role}
                  </p>

                  <button
                    type="button"
                    className="ot-btn ot-btn-secondary"
                    onClick={() => onInspectRun(row.record.run_id)}
                  >
                    View Timeline &amp; Trace &rarr;
                  </button>
                </article>
              );
            })}
          </div>
        </section>
      )}

      {/* Progressive Disclosure: Active Manual Flag JSON */}
      <details className="ot-disclosure">
        <summary>Active Manual Flag State JSON (Local Sandbox · Zero Secrets)</summary>
        <div className="ot-disclosure-body">
          <p className="ot-hint">
            Persisted locally in git-ignored{" "}
            <code className="ot-code-inline">artifacts/dev_sandbox/manual_flags.json</code>. Never
            sends requests to Flagsmith cloud or stores secrets in Git or the browser.
          </p>
          <pre className="ot-terminal">{JSON.stringify(flags, null, 2)}</pre>
        </div>
      </details>
    </div>
  );
}
