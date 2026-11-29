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
  onBackToRuns: () => void;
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
  onBackToRuns,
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
        text: "Updated locally in preview mode. Run `make -C simple_web_testing simpleUI` to execute live HTTP/1.1 rollouts.",
      });
      return;
    }

    const res = await updateManualFlags(patch);
    if (res.ok) {
      onFlagsChanged(res.data);
      setStatusBanner({
        tone: res.data.rehearsals_enabled ? "info" : "warn",
        text: res.data.rehearsals_enabled
          ? `Saved rev ${res.data.revision}: ${res.data.shutdown_mode} (${res.data.profile}, sleep ${res.data.prestop_sleep_seconds}s, drain ${res.data.drain_timeout_seconds}s).`
          : `Kill switch OFF (rev ${res.data.revision}): new rollouts are blocked with HTTP 409 gate_disabled.`,
      });
    } else {
      setStatusBanner({ tone: "fail", text: `Failed to save switch: ${res.error}` });
    }
  };

  const executeSingle = async () => {
    if (!bridgeOnline) {
      setStatusBanner({
        tone: "warn",
        text: "Sandbox bridge (:8001) is offline. Run `make -C simple_web_testing simpleUI` to execute live tests.",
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
        text: `Completed (${s.assigned_mode}): ${s.requests_completed}/${s.requests_total} saved, ${s.requests_failed} dropped, ${s.requests_unobserved} unobserved.`,
      });
    } else if (res.status === 409) {
      setStatusBanner({
        tone: "warn",
        text: `Blocked by kill switch (HTTP 409): ${res.error}`,
      });
    } else {
      setStatusBanner({
        tone: "fail",
        text: `Rollout failed (${res.status ?? "offline"}): ${res.error}`,
      });
    }
  };

  const handleRunSingle = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void executeSingle();
  };

  const handleCompareAll = async () => {
    if (!bridgeOnline) {
      setStatusBanner({
        tone: "warn",
        text: "Sandbox bridge (:8001) is offline. Run `make -C simple_web_testing simpleUI` to compare all 4 modes.",
      });
      return;
    }
    setBusyAction("compare");
    setStatusBanner({
      tone: "info",
      text: `Replaying identical ${flags.profile} workload across all 4 strategies...`,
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
        text: `4-mode matrix complete: none dropped ${broken?.requests_failed ?? 0}/${broken?.requests_total ?? 0}; sleep_then_drain saved ${safest?.requests_completed ?? 0}/${safest?.requests_total ?? 0}.`,
      });
    } else if (res.status === 409) {
      setStatusBanner({
        tone: "warn",
        text: `Blocked by kill switch (HTTP 409): ${res.error}`,
      });
    } else {
      setStatusBanner({
        tone: "fail",
        text: `Comparison failed (${res.status ?? "offline"}): ${res.error}`,
      });
    }
  };

  const lastVerdict = lastRun ? describeRunVerdict(lastRun) : null;

  return (
    <div className="ot-view">
      {/* Clean Page Header with Aligned Actions */}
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
                <a href="#switches" aria-current="page" onClick={(e) => e.preventDefault()}>
                  Feature Switches
                </a>
              </li>
            </ol>
          </nav>
          <h1 id={formHeadingId} className="ot-page-title">
            Feature Switches &amp; Rollout Controls
          </h1>
          <p className="ot-page-sub">
            Local dev sandbox (<code className="ot-code-inline">:8001</code>,{" "}
            {devHealth?.ok ? `${devHealth.data.time_scale}x time-scaled` : "preview mode"}) · zero
            Flagsmith credentials in browser · exports marked{" "}
            <code className="ot-code-inline">synthetic: true</code>.
          </p>
        </div>

        <div className="ot-page-actions">
          <span className={`ot-badge ${bridgeOnline ? "ot-badge-ok" : "ot-badge-warn"}`}>
            {bridgeOnline ? `rev ${flags.revision}` : "preview"}
          </span>
          <button
            type="button"
            className="ot-btn"
            disabled={busyAction !== null}
            onClick={() => void handleCompareAll()}
          >
            {busyAction === "compare" ? "Comparing..." : "Compare All 4 Modes"}
          </button>
          <button
            type="button"
            className="ot-btn ot-btn-primary"
            disabled={busyAction !== null}
            onClick={() => void executeSingle()}
          >
            {busyAction === "single" ? "Running..." : "Run Live Rollout"}
          </button>
        </div>
      </div>

      {!bridgeOnline && (
        <div className="ot-banner tone-warn" role="note">
          <span>
            Sandbox bridge (<code className="ot-code-inline">:8001</code>) is offline. Run{" "}
            <code className="ot-code-inline">make -C simple_web_testing simpleUI</code> to execute
            real HTTP/1.1 tests when you toggle switches.
          </span>
        </div>
      )}

      {/* Unified Linear-Style Settings Card */}
      <form
        className="ot-settings-card"
        action="/dev-api/run"
        method="POST"
        aria-labelledby={formHeadingId}
        onSubmit={handleRunSingle}
      >
        {/* Section 1: Execution Gate */}
        <div className="ot-settings-section">
          <div className="ot-setting-row">
            <div className="ot-setting-copy">
              <h2 className="ot-setting-title">
                Execution Gate <code className="ot-code-inline">rehearsals_enabled</code>
              </h2>
              <p id={killHelpId} className="ot-setting-desc">
                {flags.rehearsals_enabled
                  ? "Enabled — local rollout tests run normally. Switch off to verify HTTP 409 gate_disabled refusal."
                  : "Disabled — stop gate is active and refuses new rollouts with HTTP 409 until re-enabled."}
              </p>
            </div>

            <label htmlFor={killSwitchId} className="ot-switch-control">
              <span
                className={`ot-badge ${flags.rehearsals_enabled ? "ot-badge-ok" : "ot-badge-fail"}`}
              >
                <span
                  className={`ot-status-pip ${flags.rehearsals_enabled ? "" : "is-fail"}`}
                  aria-hidden="true"
                />
                {flags.rehearsals_enabled ? "Allowed" : "Blocked (409)"}
              </span>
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
            </label>
          </div>
        </div>

        {/* Section 2: Shutdown Strategy 2x2 Grid */}
        <div className="ot-settings-section">
          <fieldset className="ot-fieldset">
            <legend className="ot-label-upper">Shutdown Strategy (shutdown_mode)</legend>
            <div className="ot-mode-grid">
              {MODE_ORDER.map((modeId) => {
                const info = MODE_GUIDE[modeId];
                const selected = flags.shutdown_mode === modeId;
                const radioId = `mode-radio-${modeId}`;
                return (
                  <label
                    key={modeId}
                    htmlFor={radioId}
                    className={`ot-mode-card tone-${info.tone} ${selected ? "is-selected" : ""}`}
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
                    <div className="ot-mode-card-head">
                      <span className="ot-radio-label mono">{modeId}</span>
                      <span className={`ot-badge ot-badge-${info.tone}`}>{info.role}</span>
                    </div>
                    <p className="ot-setting-desc">{info.plainEnglish}</p>
                  </label>
                );
              })}
            </div>
          </fieldset>
        </div>

        {/* Section 3: Profile & Timers Side-by-Side */}
        <div className="ot-settings-section">
          <div className="ot-two-col">
            <fieldset className="ot-fieldset">
              <legend className="ot-label-upper">Traffic Profile</legend>
              <div style={{ display: "grid", gap: "10px" }}>
                {(
                  [
                    {
                      id: "long_requests" as ProfileName,
                      title: "long_requests",
                      meta: "2–20 s jobs",
                      desc: "Shows sharp contrast: slow requests drop under none & prestop_sleep, survive sleep_then_drain.",
                    },
                    {
                      id: "short_api" as ProfileName,
                      title: "short_api",
                      meta: "150–450 ms",
                      desc: "Fast JSON calls: none & drain_then_exit risk resets while prestop_sleep & sleep_then_drain stay clean.",
                    },
                  ] as const
                ).map((item) => {
                  const selected = flags.profile === item.id;
                  const radioId = `profile-radio-${item.id}`;
                  return (
                    <label
                      key={item.id}
                      htmlFor={radioId}
                      className={`ot-mode-card tone-info ${selected ? "is-selected" : ""}`}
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
                      <div className="ot-mode-card-head">
                        <span className="ot-radio-label mono">{item.title}</span>
                        <span className="ot-badge">{item.meta}</span>
                      </div>
                      <p className="ot-setting-desc">{item.desc}</p>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <fieldset className="ot-fieldset">
              <legend className="ot-label-upper">Graceful Shutdown Timers</legend>
              <div style={{ display: "grid", gap: "10px" }}>
                <div className="ot-slider-box">
                  <div className="ot-slider-head">
                    <label htmlFor={sleepId}>PreStop Sleep Window (0–15 s)</label>
                    <span className="ot-badge ot-badge-sky">{flags.prestop_sleep_seconds} s</span>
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
                  <p id={sleepHelpId} className="ot-hint" style={{ fontSize: "11.5px" }}>
                    {activeGuide.usesSleep
                      ? "Waits for EndpointSlice removal before SIGTERM arrives."
                      : `Not used by ${flags.shutdown_mode}.`}
                  </p>
                </div>

                <div className="ot-slider-box">
                  <div className="ot-slider-head">
                    <label htmlFor={drainId}>Graceful Drain Timeout (0–25 s)</label>
                    <span className="ot-badge ot-badge-sky">{flags.drain_timeout_seconds} s</span>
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
                  <p id={drainHelpId} className="ot-hint" style={{ fontSize: "11.5px" }}>
                    {activeGuide.usesDrain
                      ? "Sends Connection: close and waits for in-flight HTTP/1.1 work."
                      : `Not used by ${flags.shutdown_mode}.`}
                  </p>
                </div>
              </div>
            </fieldset>
          </div>
        </div>

        {/* Section 4: Effective Pipeline & Footer Action Row */}
        <div className="ot-settings-section">
          <div className="ot-setting-row">
            <div style={{ display: "grid", gap: "8px" }}>
              <span className="ot-label-upper">Effective Shutdown Sequence</span>
              <div className="ot-lifecycle-strip">
                <span className="ot-phase-chip is-sky">{flags.profile}</span>
                <span className="ot-phase-arrow">&rarr;</span>
                <span className={`ot-phase-chip ${activeGuide.usesSleep ? "is-active" : ""}`}>
                  {activeGuide.usesSleep ? `preStop (${flags.prestop_sleep_seconds}s)` : "No preStop"}
                </span>
                <span className="ot-phase-arrow">&rarr;</span>
                <span className="ot-phase-chip">SIGTERM</span>
                <span className="ot-phase-arrow">&rarr;</span>
                <span
                  className={`ot-phase-chip ${
                    activeGuide.usesDrain ? "is-active" : "is-fail"
                  }`}
                >
                  {activeGuide.usesDrain
                    ? `Drain (${flags.drain_timeout_seconds}s)`
                    : "Immediate Exit"}
                </span>
              </div>
            </div>

            <div className="ot-page-actions">
              <button
                type="button"
                className="ot-btn"
                disabled={busyAction !== null}
                onClick={() => void handleCompareAll()}
              >
                {busyAction === "compare" ? "Comparing..." : "Compare All 4 Modes"}
              </button>
              <button
                type="submit"
                className="ot-btn ot-btn-primary"
                disabled={busyAction !== null}
              >
                {busyAction === "single" ? "Running..." : `Run (${flags.shutdown_mode})`}
              </button>
            </div>
          </div>

          {statusBanner && (
            <div role="status" aria-live="polite" className={`ot-banner tone-${statusBanner.tone}`}>
              <span>{statusBanner.text}</span>
              {lastRun && (
                <button
                  type="button"
                  className="ot-btn ot-btn-sm"
                  onClick={() => onInspectRun(lastRun.run_id)}
                >
                  Inspect Trace &rarr;
                </button>
              )}
            </div>
          )}
        </div>
      </form>

      {/* Latest Verdict Strip (only after running a test) */}
      {lastRun && lastVerdict && (
        <div className={`ot-banner tone-${lastVerdict.tone}`} aria-live="polite">
          <div>
            <strong>{lastVerdict.headline}</strong> — {lastVerdict.detail}{" "}
            <code className="ot-code-inline">{lastRun.run_id}</code>
          </div>
          <button
            type="button"
            className="ot-btn ot-btn-sm"
            onClick={() => onInspectRun(lastRun.run_id)}
          >
            Open Run Lifecycle &rarr;
          </button>
        </div>
      )}

      {/* Live 4-Mode Comparison Rows */}
      {comparisonRows.length > 0 && (
        <section className="ot-log-panel" aria-labelledby="compare-all-heading">
          <div className="ot-log-panel-head">
            <span id="compare-all-heading" className="ot-label-upper">
              Live 4-Mode Comparison ({flags.profile})
            </span>
            <span className="ot-badge ot-badge-sky">local dev sandbox · synthetic</span>
          </div>

          <div>
            {comparisonRows.map((row) => {
              const s = row.summary;
              const okPct =
                s.requests_total > 0 ? Math.round((s.requests_completed / s.requests_total) * 100) : 0;
              const zeroDrops = s.requests_failed === 0 && s.requests_unobserved === 0;
              const guide = MODE_GUIDE[row.mode];

              return (
                <div
                  key={row.mode}
                  className="ot-run-row"
                  style={{ gridTemplateColumns: "minmax(200px, 1.4fr) repeat(3, minmax(72px, 0.5fr)) auto" }}
                >
                  <div className="ot-run-row-id">
                    <div
                      className={`ot-run-status-icon ${zeroDrops ? "" : "tone-fail"}`}
                      aria-hidden="true"
                    >
                      {zeroDrops ? "✓" : "!"}
                    </div>
                    <div className="ot-run-meta">
                      <span className="ot-run-id-text">{row.mode}</span>
                      <span className="ot-run-sub-line">{guide.role}</span>
                    </div>
                  </div>

                  <div className="ot-col-metric">
                    <span className="ot-col-metric-label">Completed</span>
                    <span className="ot-col-metric-val tone-ok">
                      {s.requests_completed}/{s.requests_total}
                    </span>
                  </div>

                  <div className="ot-col-metric">
                    <span className="ot-col-metric-label">Failed</span>
                    <span className={`ot-col-metric-val ${s.requests_failed > 0 ? "tone-fail" : ""}`}>
                      {s.requests_failed}
                    </span>
                  </div>

                  <div className="ot-col-metric">
                    <span className="ot-col-metric-label">Unobserved</span>
                    <span
                      className={`ot-col-metric-val ${s.requests_unobserved > 0 ? "tone-warn" : ""}`}
                    >
                      {s.requests_unobserved}
                    </span>
                  </div>

                  <div className="ot-run-row-end">
                    <span className={`ot-badge ${zeroDrops ? "ot-badge-ok" : "ot-badge-fail"}`}>
                      {zeroDrops ? "100% SURVIVED" : `${okPct}% (${s.requests_failed} DROPPED)`}
                    </span>
                    <button
                      type="button"
                      className="ot-btn ot-btn-ghost ot-btn-sm"
                      onClick={() => onInspectRun(row.record.run_id)}
                    >
                      Trace &rarr;
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Collapsible Flag State JSON */}
      <details className="ot-disclosure">
        <summary>Active Manual Flag State JSON (Local Sandbox · Zero Secrets)</summary>
        <div className="ot-disclosure-body">
          <p className="ot-hint">
            Stored locally in git-ignored{" "}
            <code className="ot-code-inline">artifacts/dev_sandbox/manual_flags.json</code>.
          </p>
          <pre className="ot-terminal">{JSON.stringify(flags, null, 2)}</pre>
        </div>
      </details>
    </div>
  );
}
