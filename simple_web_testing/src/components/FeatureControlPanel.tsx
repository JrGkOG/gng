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
    patch: Partial<Pick<
      ManualFlagState,
      | "rehearsals_enabled"
      | "shutdown_mode"
      | "prestop_sleep_seconds"
      | "drain_timeout_seconds"
      | "profile"
    >>,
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
          ? `Manual flag saved (rev ${res.data.revision}): mode=${res.data.shutdown_mode}, sleep=${res.data.prestop_sleep_seconds}s, drain=${res.data.drain_timeout_seconds}s.`
          : `Kill switch turned OFF (rev ${res.data.revision}): new rollouts are now blocked until you switch it back ON.`,
      });
    } else {
      setStatusBanner({ tone: "fail", text: `Could not save switch: ${res.error}` });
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
      text: `Running real local HTTP/1.1 rollout under ${flags.shutdown_mode} (${flags.profile})...`,
    });
    const res = await triggerSandboxRun(108);
    setBusyAction(null);
    if (res.ok) {
      onFlagsChanged(res.data.flags);
      setLastRun(res.data.record);
      onSandboxRunCreated(res.data.record);
      const s = res.data.summary;
      setStatusBanner({
        tone: s.requests_failed === 0 ? "ok" : "fail",
        text: `Live rollout complete (${s.assigned_mode}): ${s.requests_completed}/${s.requests_total} saved, ${s.requests_failed} dropped.`,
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
      text: `Comparing all 4 shutdown modes live on the exact same ${flags.profile} workload (~4 seconds)...`,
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
        text: `All 4 modes finished live: none dropped ${broken?.requests_failed ?? 0}/${broken?.requests_total ?? 0}, while sleep_then_drain saved ${safest?.requests_completed ?? 0}/${safest?.requests_total ?? 0}.`,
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
    <div className="nb-panel-inner">
      {/* 1. Plain-English 3-Step Intro */}
      <section className="nb-story-grid" aria-label="How Dr Doom works in three steps">
        <article className="nb-story-step">
          <span className="nb-story-num" aria-hidden="true">
            1
          </span>
          <h3>A Pod Gets Replaced</h3>
          <p>
            During a Kubernetes deploy, the old container must shut down while real HTTP requests
            are still running inside it.
          </p>
        </article>
        <article className="nb-story-step">
          <span className="nb-story-num" aria-hidden="true">
            2
          </span>
          <h3>Switch the Strategy</h3>
          <p>
            Use the manual feature switches below to pick how the old pod shuts down — or flip the
            kill switch OFF to block new runs.
          </p>
        </article>
        <article className="nb-story-step">
          <span className="nb-story-num" aria-hidden="true">
            3
          </span>
          <h3>See Saved vs Dropped</h3>
          <p>
            Run a live local HTTP/1.1 test in ~1 second and see immediately which mode drops user
            requests and which saves 100%.
          </p>
        </article>
      </section>

      {!bridgeOnline && (
        <div className="nb-alert" role="note">
          <span>
            <strong>[PREVIEW MODE]</strong> The local feature-switch sandbox bridge (
            <code className="nb-code-inline">:8001</code>) is not running. Start both the UI and
            sandbox together with{" "}
            <code className="nb-code-inline">make -C simple_web_testing simpleUI</code> to execute
            live rollout tests when you flip switches.
          </span>
        </div>
      )}

      {/* 2. Manual Feature-Flag Switch Form */}
      <section className="nb-card" aria-labelledby={formHeadingId}>
        <div className="nb-card-head">
          <div>
            <h2 id={formHeadingId} className="nb-card-title">
              Manual Feature-Flag Switcher (Dev Sandbox)
            </h2>
            <p className="nb-card-sub">
              Local testing switches only · zero Flagsmith keys in browser · runs Area A&apos;s real
              aiohttp service locally (time-scaled)
            </p>
          </div>
          <span className={`nb-badge ${bridgeOnline ? "nb-badge-ok" : "nb-badge-warn"}`}>
            {bridgeOnline ? `LIVE SANDBOX · REV ${flags.revision}` : "PREVIEW ONLY"}
          </span>
        </div>

        <form
          className="nb-form"
          action="/dev-api/run"
          method="POST"
          aria-labelledby={formHeadingId}
          onSubmit={handleRunSingle}
        >
          {/* Kill Switch: rehearsals_enabled */}
          <div className={`nb-killswitch-row ${flags.rehearsals_enabled ? "" : "is-off"}`}>
            <div>
              <label htmlFor={killSwitchId} className="nb-switch-label">
                <input
                  id={killSwitchId}
                  name="rehearsals_enabled"
                  type="checkbox"
                  checked={flags.rehearsals_enabled}
                  onChange={(e) => void applyPatch({ rehearsals_enabled: e.target.checked })}
                  aria-describedby={killHelpId}
                  role={nativeSwitch ? undefined : "switch"}
                  className={nativeSwitch ? undefined : "nb-switch-fallback"}
                  {...({ switch: "" } as Record<string, string>)}
                />
                <span>
                  Kill Switch: <code className="nb-code-inline">rehearsals_enabled</code>
                </span>
              </label>
              <p id={killHelpId} className="nb-hint">
                {flags.rehearsals_enabled
                  ? "ON — New rollout tests are allowed. Flip OFF to verify that the gate blocks new runs immediately."
                  : "OFF — Gate is closed! Clicking Run below will be refused (HTTP 409) until you flip this switch back ON."}
              </p>
            </div>
            <span
              className={`nb-badge ${flags.rehearsals_enabled ? "nb-badge-ok" : "nb-badge-fail"}`}
            >
              {flags.rehearsals_enabled ? "ON · ALLOWED" : "OFF · BLOCKED"}
            </span>
          </div>

          {/* 4-Way Shutdown Strategy Radio Group */}
          <fieldset className="nb-fieldset">
            <legend className="nb-legend">
              1. Pick Shutdown Strategy (shutdown_mode feature flag)
            </legend>
            <div className="nb-mode-grid">
              {MODE_ORDER.map((modeId) => {
                const info = MODE_GUIDE[modeId];
                const selected = flags.shutdown_mode === modeId;
                const radioId = `mode-radio-${modeId}`;
                return (
                  <label
                    key={modeId}
                    htmlFor={radioId}
                    className={`nb-mode-option ${selected ? "is-selected" : ""}`}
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
                    <div className="nb-mode-option-head">
                      <span className="nb-mode-radio-dot">{info.label}</span>
                      <span className={`nb-badge nb-badge-${info.tone}`}>{info.riskTag}</span>
                    </div>
                    <p className="nb-mode-desc">{info.plainEnglish}</p>
                    <p className="nb-mode-impact">
                      <strong>Users see:</strong> {info.whatHappensToUsers}
                    </p>
                  </label>
                );
              })}
            </div>
          </fieldset>

          {/* Traffic Profile Radio Group */}
          <fieldset className="nb-fieldset">
            <legend className="nb-legend">2. Pick Simulated Traffic Profile</legend>
            <div className="nb-radio-inline">
              {(
                [
                  {
                    id: "long_requests" as ProfileName,
                    title: "Long Requests (2–20 s jobs)",
                    desc: "Best for seeing the difference clearly: slow requests fail under none and prestop_sleep, but survive sleep_then_drain.",
                  },
                  {
                    id: "short_api" as ProfileName,
                    title: "Short API Calls (150–450 ms)",
                    desc: "Fast JSON endpoints: none and drain_then_exit can drop/reject traffic while prestop_sleep and sleep_then_drain succeed.",
                  },
                ] as const
              ).map((item) => {
                const selected = flags.profile === item.id;
                const radioId = `profile-radio-${item.id}`;
                return (
                  <label
                    key={item.id}
                    htmlFor={radioId}
                    className={`nb-mode-option ${selected ? "is-selected" : ""}`}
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
                    <span className="nb-mode-radio-dot">{item.title}</span>
                    <p className="nb-mode-impact">{item.desc}</p>
                  </label>
                );
              })}
            </div>
          </fieldset>

          {/* Timing Sliders */}
          <fieldset className="nb-fieldset">
            <legend className="nb-legend">3. Tune Shutdown Timings (Optional)</legend>
            <div className="nb-slider-grid">
              <div className="nb-slider-field">
                <div className="nb-slider-head">
                  <label htmlFor={sleepId}>PreStop Sleep (0–15 s)</label>
                  <span className="nb-slider-value">{flags.prestop_sleep_seconds} s</span>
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
                  className="nb-slider"
                  style={sliderStyle(0, 15, flags.prestop_sleep_seconds)}
                  onChange={(e) =>
                    void applyPatch({ prestop_sleep_seconds: Number(e.target.value) })
                  }
                />
                <p id={sleepHelpId} className="nb-hint">
                  {activeGuide.usesSleep
                    ? "Keeps the pod alive after Kubernetes starts stopping it so load balancers stop sending new requests."
                    : `Not used by ${flags.shutdown_mode} (switch to prestop_sleep or sleep_then_drain to adjust).`}
                </p>
              </div>

              <div className="nb-slider-field">
                <div className="nb-slider-head">
                  <label htmlFor={drainId}>Graceful Drain Timeout (0–25 s)</label>
                  <span className="nb-slider-value">{flags.drain_timeout_seconds} s</span>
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
                  className="nb-slider"
                  style={sliderStyle(0, 25, flags.drain_timeout_seconds)}
                  onChange={(e) =>
                    void applyPatch({ drain_timeout_seconds: Number(e.target.value) })
                  }
                />
                <p id={drainHelpId} className="nb-hint">
                  {activeGuide.usesDrain
                    ? "Maximum extra time after SIGTERM to let requests already inside the pod finish cleanly."
                    : `Not used by ${flags.shutdown_mode} (switch to drain_then_exit or sleep_then_drain to adjust).`}
                </p>
              </div>
            </div>
          </fieldset>

          {/* Live Step Preview */}
          <div>
            <p className="nb-hint" style={{ marginBlockEnd: "0.45rem" }}>
              <strong>What happens when you trigger a rollout with your current switches:</strong>
            </p>
            <div className="nb-step-strip">
              <div className="nb-step-box is-active">
                <strong>Step 1 · Traffic</strong>
                <span>
                  {flags.profile === "long_requests"
                    ? "8 requests (up to 20 s)"
                    : "12 fast API requests"}
                </span>
              </div>
              <div className={`nb-step-box ${activeGuide.usesSleep ? "is-active" : "is-skipped"}`}>
                <strong>Step 2 · PreStop Sleep</strong>
                <span>
                  {activeGuide.usesSleep
                    ? `Waits ${flags.prestop_sleep_seconds} s before SIGTERM`
                    : "Skipped (0 s)"}
                </span>
              </div>
              <div className={`nb-step-box ${activeGuide.usesDrain ? "is-active" : "is-skipped"}`}>
                <strong>Step 3 · Drain</strong>
                <span>
                  {activeGuide.usesDrain
                    ? `Finishes active work (up to ${flags.drain_timeout_seconds} s)`
                    : "Skipped (hard kills active work)"}
                </span>
              </div>
              <div className="nb-step-box">
                <strong>Step 4 · Outcome</strong>
                <span>{activeGuide.riskTag}</span>
              </div>
            </div>
          </div>

          {/* Primary & Secondary Run Buttons */}
          <div className="nb-action-row">
            <button
              type="submit"
              className="nb-btn nb-btn-primary nb-btn-lg"
              disabled={busyAction !== null}
            >
              {busyAction === "single"
                ? "Running Live Rollout..."
                : `Run Live Test (${flags.shutdown_mode})`}
            </button>
            <button
              type="button"
              className="nb-btn nb-btn-lg"
              disabled={busyAction !== null}
              onClick={() => void handleCompareAll()}
            >
              {busyAction === "compare"
                ? "Comparing All 4 Modes..."
                : "Compare All 4 Modes Side-by-Side"}
            </button>
          </div>

          {statusBanner && (
            <div
              role="status"
              aria-live="polite"
              className={`nb-alert ${statusBanner.tone === "fail" ? "nb-alert-danger" : ""}`}
            >
              <span>
                <strong>[{statusBanner.tone.toUpperCase()}]</strong> {statusBanner.text}
              </span>
            </div>
          )}
        </form>
      </section>

      {/* 3. Latest Single Live Result */}
      {lastRun && lastVerdict && (
        <section className={`nb-verdict-banner tone-${lastVerdict.tone}`} aria-live="polite">
          <div>
            <p className="nb-verdict-title">{lastVerdict.headline}</p>
            <p className="nb-verdict-detail">
              {lastVerdict.detail} (Local dev sandbox run{" "}
              <code className="nb-code-inline">{lastRun.run_id}</code>)
            </p>
          </div>
          <button
            type="button"
            className="nb-btn"
            onClick={() => onInspectRun(lastRun.run_id)}
          >
            Inspect Full Timeline &rarr;
          </button>
        </section>
      )}

      {/* 4. Side-by-Side 4-Mode Comparison Cards */}
      {comparisonRows.length > 0 && (
        <section className="nb-card" aria-labelledby="compare-all-heading">
          <div className="nb-card-head">
            <div>
              <h2 id="compare-all-heading" className="nb-card-title">
                Live 4-Mode Comparison ({flags.profile})
              </h2>
              <p className="nb-card-sub">
                Exact same requests sent to all 4 shutdown strategies in real local HTTP/1.1 runs
              </p>
            </div>
            <span className="nb-badge nb-badge-warn">LOCAL DEV SANDBOX · SIMULATED TRAFFIC</span>
          </div>

          <div className="nb-compare-grid">
            {comparisonRows.map((row) => {
              const s = row.summary;
              const savedPct =
                s.requests_total > 0 ? Math.round((s.requests_completed / s.requests_total) * 100) : 0;
              const zeroDrops = s.requests_failed === 0 && s.requests_unobserved === 0;
              const guide = MODE_GUIDE[row.mode];
              return (
                <article
                  key={row.mode}
                  className={`nb-compare-card ${zeroDrops ? "tone-ok" : "tone-fail"}`}
                >
                  <div className="nb-mode-option-head">
                    <strong>{guide.label}</strong>
                    <span className={`nb-badge ${zeroDrops ? "nb-badge-ok" : "nb-badge-fail"}`}>
                      {zeroDrops ? "0 DROPPED" : `${s.requests_failed} DROPPED`}
                    </span>
                  </div>
                  <div
                    className="nb-progress-track"
                    role="img"
                    aria-label={`${savedPct}% requests saved (${s.requests_completed} of ${s.requests_total})`}
                  >
                    <div className="nb-progress-fill" style={{ width: `${savedPct}%` }} />
                  </div>
                  <p className="nb-hint">
                    <strong>{s.requests_completed}</strong> saved ·{" "}
                    <strong>{s.requests_failed}</strong> dropped ·{" "}
                    <strong>{s.requests_unobserved}</strong> unknown ({savedPct}%)
                  </p>
                  <button
                    type="button"
                    className="nb-btn"
                    onClick={() => onInspectRun(row.record.run_id)}
                  >
                    Inspect Run
                  </button>
                </article>
              );
            })}
          </div>
        </section>
      )}

      {/* 5. Progressive Disclosure: Active Manual Flag JSON */}
      <details className="nb-disclosure">
        <summary>Inspect Active Manual Flag JSON (Local Sandbox · Zero Secrets)</summary>
        <div className="nb-disclosure-body">
          <p className="nb-hint">
            Stored locally in git-ignored{" "}
            <code className="nb-code-inline">artifacts/dev_sandbox/manual_flags.json</code>. Never
            touches Flagsmith cloud or commits secrets.
          </p>
          <pre className="nb-pre">{JSON.stringify(flags, null, 2)}</pre>
        </div>
      </details>
    </div>
  );
}
