import { useEffect, useId, useState } from "react";
import type { CSSProperties, FormEvent } from "react";
import {
  MODE_GUIDE,
  SYNTHETIC_LOAD_PRESETS,
  describeRunVerdict,
  formatModeName,
  formatModeShortName,
  formatPct,
  formatProfileName,
  triggerCompareAll,
  triggerKindRehearse,
  triggerSandboxRun,
  triggerSimulateBatch,
  updateManualFlags,
  type DevHealth,
  type Fetched,
  type KindRehearseResponse,
  type ManualFlagState,
  type ManualFlagUpdate,
  type ProfileName,
  type RunRecord,
  type SandboxBatchResponse,
  type SandboxComparisonRow,
  type ShutdownModeName,
} from "../api";

interface FeatureControlPanelProps {
  devHealth: Fetched<DevHealth> | null;
  flags: ManualFlagState;
  onFlagsChanged: (next: ManualFlagState) => void;
  onSandboxRunCreated: (record: RunRecord) => void;
  onKindRunPublished?: () => void;
  onInspectRun: (runId: string) => void;
  onBackToRuns: () => void;
}

const MODE_ORDER: ShutdownModeName[] = [
  "none",
  "prestop_sleep",
  "drain_then_exit",
  "sleep_then_drain",
];

const BATCH_SIZE_OPTIONS = [3, 6, 9, 12, 15] as const;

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
  onKindRunPublished,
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
  const usersId = useId();
  const usersHelpId = useId();
  const concId = useId();
  const concHelpId = useId();
  const slowPctId = useId();
  const slowPctHelpId = useId();
  const kindSeedId = useId();

  const [nativeSwitch, setNativeSwitch] = useState(true);
  const [busyAction, setBusyAction] = useState<"single" | "compare" | "batch" | "kind" | null>(
    null,
  );
  const [batchSize, setBatchSize] = useState<number>(6);
  const [kindSeed, setKindSeed] = useState<number>(10);
  const [kindElapsedSec, setKindElapsedSec] = useState<number>(0);
  const [lastKindResult, setLastKindResult] = useState<KindRehearseResponse | null>(null);
  const [statusBanner, setStatusBanner] = useState<{
    tone: "ok" | "fail" | "warn" | "info";
    text: string;
  } | null>(null);
  const [lastRun, setLastRun] = useState<RunRecord | null>(null);
  const [comparisonRows, setComparisonRows] = useState<SandboxComparisonRow[]>([]);
  const [batchResult, setBatchResult] = useState<SandboxBatchResponse | null>(null);

  useEffect(() => {
    setNativeSwitch(supportsNativeSwitch());
  }, []);

  useEffect(() => {
    if (busyAction !== "kind") {
      setKindElapsedSec(0);
      return;
    }
    const started = Date.now();
    const timer = window.setInterval(() => {
      setKindElapsedSec(Math.floor((Date.now() - started) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [busyAction]);

  const bridgeOnline = devHealth?.ok === true;
  const activeGuide = MODE_GUIDE[flags.shutdown_mode];

  const applyPatch = async (patch: ManualFlagUpdate) => {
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
      onFlagsChanged({ ...optimistic, ...res.data });
      setStatusBanner({
        tone: res.data.rehearsals_enabled ? "info" : "warn",
        text: res.data.rehearsals_enabled
          ? `Saved rev ${res.data.revision}: ${formatModeName(res.data.shutdown_mode)} · ${res.data.synthetic_users} users (c=${res.data.concurrency}, ${res.data.slow_request_pct}% slow).`
          : `Kill switch OFF (rev ${res.data.revision}): new rollouts are blocked with HTTP 409.`,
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
      text: `Executing local HTTP/1.1 rollout (${flags.synthetic_users} synthetic users, c=${flags.concurrency}) under ${formatModeName(flags.shutdown_mode)}...`,
    });
    const res = await triggerSandboxRun(108);
    setBusyAction(null);
    if (res.ok) {
      onFlagsChanged({ ...flags, ...res.data.flags });
      setLastRun(res.data.record);
      onSandboxRunCreated(res.data.record);
      const s = res.data.summary;
      setStatusBanner({
        tone: s.requests_failed === 0 && s.requests_unobserved === 0 ? "ok" : "fail",
        text: `Completed (${formatModeName(s.assigned_mode)}): ${s.requests_completed}/${s.requests_total} saved, ${s.requests_failed} dropped, ${s.requests_unobserved} unobserved.`,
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
      text: `Replaying identical ${flags.synthetic_users}-user ${formatProfileName(flags.profile)} workload across all 4 strategies...`,
    });
    const res = await triggerCompareAll(108);
    setBusyAction(null);
    if (res.ok) {
      onFlagsChanged({ ...flags, ...res.data.flags });
      setComparisonRows(res.data.comparisons);
      const latest = res.data.comparisons[res.data.comparisons.length - 1]?.record ?? null;
      setLastRun(latest);
      res.data.comparisons.forEach((row) => onSandboxRunCreated(row.record));
      const safest = res.data.comparisons.find((c) => c.mode === "sleep_then_drain")?.summary;
      const broken = res.data.comparisons.find((c) => c.mode === "none")?.summary;
      setStatusBanner({
        tone: "ok",
        text: `4-mode matrix complete (${flags.synthetic_users} users each): Immediate Exit dropped ${broken?.requests_failed ?? 0}/${broken?.requests_total ?? 0}; Coordinated Sleep & Drain saved ${safest?.requests_completed ?? 0}/${safest?.requests_total ?? 0}.`,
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

  const handleSimulateBatch = async () => {
    if (!bridgeOnline) {
      setStatusBanner({
        tone: "warn",
        text: "Sandbox bridge (:8001) is offline. Run `make -C simple_web_testing simpleUI` to run a multi-user batch.",
      });
      return;
    }
    setBusyAction("batch");
    setStatusBanner({
      tone: "info",
      text: `Simulating ${batchSize} distinct virtual identities (${flags.synthetic_users} reqs each) across 3 experiment arms...`,
    });
    const res = await triggerSimulateBatch(batchSize, 900001);
    setBusyAction(null);
    if (res.ok) {
      onFlagsChanged({ ...flags, ...res.data.flags });
      setBatchResult(res.data);
      res.data.runs.forEach((row) => onSandboxRunCreated(row.record));
      const latest = res.data.runs[res.data.runs.length - 1]?.record ?? null;
      if (latest) setLastRun(latest);
      const totalReqs = Object.values(res.data.arms).reduce((acc, a) => acc + a.requests_total, 0);
      const totalDrops = Object.values(res.data.arms).reduce((acc, a) => acc + a.requests_failed, 0);
      setStatusBanner({
        tone: "ok",
        text: `Multi-user batch ${res.data.batch_id} complete: ${res.data.identity_count} virtual identities (${totalReqs} total requests, ${totalDrops} dropped across 3 arms).`,
      });
    } else if (res.status === 409) {
      setStatusBanner({
        tone: "warn",
        text: `Blocked by kill switch (HTTP 409): ${res.error}`,
      });
    } else {
      setStatusBanner({
        tone: "fail",
        text: `Batch simulation failed (${res.status ?? "offline"}): ${res.error}`,
      });
    }
  };

  const handleRunKindRehearse = async () => {
    if (!bridgeOnline) {
      setStatusBanner({
        tone: "warn",
        text: "Control bridge (:8001) is offline. Run `make -C simple_web_testing simpleUI` to trigger real kind rollouts.",
      });
      return;
    }
    setBusyAction("kind");
    setLastKindResult(null);
    setStatusBanner({
      tone: "info",
      text: `Running real Kubernetes (kind-dr-doom) rollout under ${formatModeName(flags.shutdown_mode)} (${formatProfileName(flags.profile)}, seed ${kindSeed})... real 1x cluster rollout takes ~30–90 s.`,
    });
    const res = await triggerKindRehearse({
      mode: flags.shutdown_mode,
      profile: flags.profile,
      seed: kindSeed,
    });
    setBusyAction(null);
    if (res.ok) {
      setLastKindResult(res.data);
      setLastRun(res.data.record);
      setKindSeed((prev) => prev + 1);
      onKindRunPublished?.();
      const s = res.data.summary;
      setStatusBanner({
        tone: s.requests_failed === 0 && s.requests_unobserved === 0 ? "ok" : "fail",
        text: `Published real MEASURED kind run ${res.data.record.run_id} (${formatModeName(res.data.mode)}): ${s.requests_completed}/${s.requests_total} saved, ${s.requests_failed} dropped — synced to artifacts/demo/runs/ for Main Web UI (:5173).`,
      });
    } else if (res.status === 409) {
      setStatusBanner({
        tone: "warn",
        text: `Blocked (${res.error}): ${res.error === "gate_disabled" ? "Turn Rehearsals Kill Switch ON first." : "Another kind rollout is currently running."}`,
      });
    } else {
      setStatusBanner({
        tone: "fail",
        text: `Real kind rollout failed (${res.status ?? "offline"}): ${res.error}`,
      });
    }
  };

  const lastVerdict = lastRun ? describeRunVerdict(lastRun) : null;
  const activePresetId = SYNTHETIC_LOAD_PRESETS.find(
    (p) =>
      p.synthetic_users === flags.synthetic_users &&
      p.concurrency === flags.concurrency &&
      p.slow_request_pct === flags.slow_request_pct,
  )?.id;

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
            Feature Switches &amp; Synthetic Load Controls
          </h1>
          <p className="ot-page-sub">
            Local dev sandbox (<code className="ot-code-inline">:8001</code>,{" "}
            {devHealth?.ok ? `${devHealth.data.time_scale}x time-scaled` : "preview mode"}) · zero
            Flagsmith keys · all exports tagged <code className="ot-code-inline">synthetic: true</code>.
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
              <h2 className="ot-setting-title">Rehearsals Kill Switch</h2>
              <p id={killHelpId} className="ot-setting-desc">
                {flags.rehearsals_enabled
                  ? "Enabled — local rollout tests and synthetic batches run normally. Flip off to verify HTTP 409 refusal."
                  : "Disabled — stop gate is active and refuses single, 4-mode, and batch runs with HTTP 409."}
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
            <legend className="ot-label-upper">Shutdown Strategy</legend>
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
                      <span className="ot-radio-label">{info.label}</span>
                      <span className={`ot-badge ot-badge-${info.tone}`}>{info.role}</span>
                    </div>
                    <p className="ot-setting-desc">{info.plainEnglish}</p>
                    <p className="ot-hint" style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                      <strong style={{ color: "var(--text-secondary)", fontWeight: 500 }}>
                        User impact:
                      </strong>{" "}
                      {info.whatHappensToUsers}
                    </p>
                  </label>
                );
              })}
            </div>
          </fieldset>
        </div>

        {/* Section 3: Synthetic Users & Load Controls (Dev Sandbox Only) */}
        <div className="ot-settings-section">
          <div className="ot-setting-row">
            <div className="ot-setting-copy">
              <h2 className="ot-setting-title">Synthetic Users &amp; Virtual Load</h2>
              <p className="ot-setting-desc">
                Scale simulated virtual HTTP/1.1 users per rollout (4–100) and concurrent
                connections (1–64) deterministically from the run seed.
              </p>
            </div>

            <div className="ot-segmented" role="group" aria-label="Synthetic user load presets">
              {SYNTHETIC_LOAD_PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className="ot-seg-btn"
                  aria-pressed={activePresetId === preset.id}
                  onClick={() =>
                    void applyPatch({
                      synthetic_users: preset.synthetic_users,
                      concurrency: preset.concurrency,
                      slow_request_pct: preset.slow_request_pct,
                    })
                  }
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <div className="ot-three-col">
            <div className="ot-slider-box">
              <div className="ot-slider-head">
                <label htmlFor={usersId}>Synthetic Users (Requests)</label>
                <span className="ot-badge ot-badge-ok">{flags.synthetic_users} users</span>
              </div>
              <input
                id={usersId}
                name="synthetic_users"
                type="range"
                min={4}
                max={100}
                step={2}
                value={flags.synthetic_users}
                aria-valuetext={`${flags.synthetic_users} synthetic users`}
                aria-describedby={usersHelpId}
                className="ot-slider"
                style={sliderStyle(4, 100, flags.synthetic_users)}
                onChange={(e) => void applyPatch({ synthetic_users: Number(e.target.value) })}
              />
              <p id={usersHelpId} className="ot-hint" style={{ fontSize: "11.5px" }}>
                Total simulated HTTP/1.1 requests fired across the rollout window.
              </p>
            </div>

            <div className="ot-slider-box">
              <div className="ot-slider-head">
                <label htmlFor={concId}>Concurrent Connections</label>
                <span className="ot-badge ot-badge-sky">
                  {Math.min(flags.concurrency, flags.synthetic_users)} sockets
                </span>
              </div>
              <input
                id={concId}
                name="concurrency"
                type="range"
                min={1}
                max={64}
                step={1}
                value={flags.concurrency}
                aria-valuetext={`${flags.concurrency} concurrent connections`}
                aria-describedby={concHelpId}
                className="ot-slider"
                style={sliderStyle(1, 64, flags.concurrency)}
                onChange={(e) => void applyPatch({ concurrency: Number(e.target.value) })}
              />
              <p id={concHelpId} className="ot-hint" style={{ fontSize: "11.5px" }}>
                Max parallel HTTP/1.1 clients open against the local aiohttp pod.
              </p>
            </div>

            <div className="ot-slider-box">
              <div className="ot-slider-head">
                <label htmlFor={slowPctId}>Slow-Job Users (%)</label>
                <span className="ot-badge ot-badge-warn">{flags.slow_request_pct}%</span>
              </div>
              <input
                id={slowPctId}
                name="slow_request_pct"
                type="range"
                min={0}
                max={80}
                step={5}
                value={flags.slow_request_pct}
                aria-valuetext={`${flags.slow_request_pct} percent slow requests`}
                aria-describedby={slowPctHelpId}
                className="ot-slider"
                style={sliderStyle(0, 80, flags.slow_request_pct)}
                onChange={(e) => void applyPatch({ slow_request_pct: Number(e.target.value) })}
              />
              <p id={slowPctHelpId} className="ot-hint" style={{ fontSize: "11.5px" }}>
                Share of virtual users running long 14–20 s jobs or slow request tails.
              </p>
            </div>
          </div>
        </div>

        {/* Section 4: Profile & Shutdown Timers Side-by-Side */}
        <div className="ot-settings-section">
          <div className="ot-two-col">
            <fieldset className="ot-fieldset">
              <legend className="ot-label-upper">Traffic Profile</legend>
              <div style={{ display: "grid", gap: "10px" }}>
                {(
                  [
                    {
                      id: "long_requests" as ProfileName,
                      title: "Long-Running Requests",
                      meta: "up to 20 s jobs",
                      desc: "Sharpest contrast: long jobs drop under Immediate Exit and Pre-Stop Sleep, and survive under Coordinated Sleep & Drain.",
                    },
                    {
                      id: "short_api" as ProfileName,
                      title: "Short API Calls",
                      meta: "150–450 ms",
                      desc: "Fast JSON calls: Immediate Exit and Immediate Drain risk connection resets while Pre-Stop Sleep and Coordinated Sleep & Drain stay clean.",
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
                        <span className="ot-radio-label">{item.title}</span>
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
                    <label htmlFor={sleepId}>Pre-Stop Sleep Window (0–15 s)</label>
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
                      : `Not used by ${formatModeName(flags.shutdown_mode)}.`}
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
                      : `Not used by ${formatModeName(flags.shutdown_mode)}.`}
                  </p>
                </div>
              </div>
            </fieldset>
          </div>
        </div>

        {/* Section 5: Multi-Identity Split Batch Simulator */}
        <div className="ot-settings-section">
          <div className="ot-setting-row">
            <div className="ot-setting-copy">
              <h2 className="ot-setting-title">Multi-Identity Traffic Split Simulator</h2>
              <p className="ot-setting-desc">
                Run a batch of distinct synthetic identities evenly across the 3 experiment arms
                (Pre-Stop Sleep Only, Coordinated Sleep &amp; Drain, and Immediate Graceful Drain)
                locally.
              </p>
            </div>

            <div className="ot-page-actions">
              <div className="ot-segmented" role="group" aria-label="Number of synthetic identities">
                {BATCH_SIZE_OPTIONS.map((count) => (
                  <button
                    key={count}
                    type="button"
                    className="ot-seg-btn"
                    aria-pressed={batchSize === count}
                    onClick={() => setBatchSize(count)}
                  >
                    {count} IDs
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="ot-btn ot-btn-white"
                disabled={busyAction !== null}
                onClick={() => void handleSimulateBatch()}
              >
                {busyAction === "batch"
                  ? `Simulating ${batchSize} IDs...`
                  : `Simulate ${batchSize}-User Batch`}
              </button>
            </div>
          </div>
        </div>

        {/* Section 5.5: Real Kubernetes (kind) Rollout -> Auto-Sync to Main Web UI (:5173) */}
        <div className="ot-settings-section">
          <div className="ot-setting-row">
            <div className="ot-setting-copy">
              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px" }}>
                <h2 className="ot-setting-title">
                  Real Kubernetes (<code className="ot-code-inline">kind</code>) Rollout &rarr;
                  Sync to Main Web UI (<code className="ot-code-inline">:5173</code>)
                </h2>
                <span className="ot-badge ot-badge-ok">MEASURED · REAL KIND</span>
              </div>
              <p className="ot-setting-desc">
                Runs the real <code className="ot-code-inline">doom rehearse</code> CLI on{" "}
                <code className="ot-code-inline">kind-dr-doom</code> using your selected{" "}
                <strong>{formatModeName(flags.shutdown_mode)}</strong> strategy and{" "}
                <strong>{formatProfileName(flags.profile)}</strong> profile (~30–90 s real 1x
                cluster rollout), then automatically publishes the measured{" "}
                <code className="ot-code-inline">run-record-*.json</code> to{" "}
                <code className="ot-code-inline">artifacts/demo/runs/</code> so{" "}
                <code className="ot-code-inline">make api</code> +{" "}
                <code className="ot-code-inline">web/</code> (<code className="ot-code-inline">:5173</code>)
                update live.
              </p>
            </div>

            <div className="ot-page-actions">
              <label htmlFor={kindSeedId} className="mono" style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                Seed
              </label>
              <input
                id={kindSeedId}
                type="number"
                min={1}
                max={999999}
                className="ot-input mono"
                value={kindSeed}
                onChange={(e) => setKindSeed(Math.max(1, Number(e.target.value) || 1))}
                style={{ inlineSize: "88px" }}
              />
              <button
                type="button"
                className="ot-btn ot-btn-primary"
                disabled={busyAction !== null}
                onClick={() => void handleRunKindRehearse()}
              >
                {busyAction === "kind"
                  ? `Running on kind (${kindElapsedSec}s)...`
                  : `Run on kind (${formatModeShortName(flags.shutdown_mode)}) → :5173`}
              </button>
            </div>
          </div>

          {busyAction === "kind" && (
            <div className="ot-banner tone-info" role="status" aria-live="polite">
              <span>
                <strong>Real Kubernetes rollout in progress ({kindElapsedSec}s elapsed):</strong>{" "}
                deploying <code className="ot-code-inline">dr-doom-sample:local</code> on{" "}
                <code className="ot-code-inline">kind-dr-doom</code> under{" "}
                <strong>{formatModeName(flags.shutdown_mode)}</strong> — typical duration is 30–90 s.
              </span>
            </div>
          )}

          {lastKindResult && (
            <div
              className={`ot-banner ${
                lastKindResult.summary.requests_failed === 0 &&
                lastKindResult.summary.requests_unobserved === 0
                  ? "tone-ok"
                  : "tone-warn"
              }`}
              role="status"
            >
              <span>
                <strong>
                  MEASURED ({lastKindResult.verdict.toUpperCase()}) ·{" "}
                  {formatModeName(lastKindResult.mode)}:
                </strong>{" "}
                {lastKindResult.summary.requests_completed}/{lastKindResult.summary.requests_total}{" "}
                saved, {lastKindResult.summary.requests_failed} dropped. Published to{" "}
                <code className="ot-code-inline">artifacts/demo/runs/</code> — visible on{" "}
                <strong>Main Web UI (:5173)</strong> (if <code className="ot-code-inline">make api</code>{" "}
                was started before any runs existed, restart <code className="ot-code-inline">make api</code> once).
              </span>
              <button
                type="button"
                className="ot-btn ot-btn-sm"
                onClick={() => onInspectRun(lastKindResult.record.run_id)}
              >
                Inspect Measured Run &rarr;
              </button>
            </div>
          )}
        </div>

        {/* Section 6: Effective Pipeline & Footer Action Row */}
        <div className="ot-settings-section">
          <div className="ot-setting-row">
            <div style={{ display: "grid", gap: "8px" }}>
              <span className="ot-label-upper">Effective Shutdown Sequence</span>
              <div className="ot-lifecycle-strip">
                <span className="ot-phase-chip is-sky">
                  {flags.synthetic_users} users · c={Math.min(flags.concurrency, flags.synthetic_users)}
                </span>
                <span className="ot-phase-arrow">&rarr;</span>
                <span className={`ot-phase-chip ${activeGuide.usesSleep ? "is-active" : ""}`}>
                  {activeGuide.usesSleep ? `preStop (${flags.prestop_sleep_seconds}s)` : "No preStop"}
                </span>
                <span className="ot-phase-arrow">&rarr;</span>
                <span className="ot-phase-chip">SIGTERM</span>
                <span className="ot-phase-arrow">&rarr;</span>
                <span
                  className={`ot-phase-chip ${activeGuide.usesDrain ? "is-active" : "is-fail"}`}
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
                {busyAction === "single"
                  ? "Running..."
                  : `Run (${formatModeShortName(flags.shutdown_mode)})`}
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

      {/* Latest Verdict Strip */}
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

      {/* Multi-Identity Batch Arm Summary */}
      {batchResult && (
        <section className="ot-card" aria-labelledby="batch-result-heading">
          <div className="ot-card-head">
            <div>
              <h2 id="batch-result-heading" className="ot-card-title">
                Multi-Identity Batch Results ({batchResult.identity_count} synthetic identities)
              </h2>
              <p className="ot-card-sub">
                Batch <code className="ot-code-inline">{batchResult.batch_id}</code> ·{" "}
                {batchResult.flags.synthetic_users} reqs/identity · c={batchResult.flags.concurrency}
              </p>
            </div>
            <span className="ot-badge ot-badge-warn">SYNTHETIC LOCAL BATCH</span>
          </div>

          <div className="ot-strategy-matrix">
            {(["prestop_sleep", "sleep_then_drain", "drain_then_exit"] as const).map((arm) => {
              const s = batchResult.arms[arm];
              if (!s) return null;
              const clean = s.requests_failed === 0 && s.requests_unobserved === 0;
              return (
                <article
                  key={arm}
                  className={`ot-strategy-col ${clean ? "is-winner" : ""}`}
                >
                  <div className="ot-card-head">
                    <span style={{ fontWeight: 600, fontSize: "14px", color: "var(--text-strong)" }}>
                      {formatModeName(arm)}
                    </span>
                    <span className={`ot-badge ${clean ? "ot-badge-ok" : "ot-badge-fail"}`}>
                      {s.zero_drop_runs}/{s.identities} clean
                    </span>
                  </div>
                  <div className="ot-strategy-kpis">
                    <div className="ot-col-metric">
                      <span className="ot-col-metric-label">Survival</span>
                      <span
                        className={`ot-kpi-figure ${clean ? "tone-ok" : "tone-fail"}`}
                        style={{ fontSize: "20px" }}
                      >
                        {formatPct(s.survival_rate)}
                      </span>
                    </div>
                    <div className="ot-col-metric">
                      <span className="ot-col-metric-label">Dropped</span>
                      <span
                        className={`ot-kpi-figure ${s.requests_failed > 0 ? "tone-fail" : ""}`}
                        style={{ fontSize: "20px" }}
                      >
                        {s.requests_failed}
                      </span>
                    </div>
                  </div>
                  <span className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                    {s.requests_completed}/{s.requests_total} ok · {s.requests_unobserved} unobs
                  </span>
                </article>
              );
            })}
          </div>
        </section>
      )}

      {/* Live 4-Mode Comparison Rows */}
      {comparisonRows.length > 0 && (
        <section className="ot-log-panel" aria-labelledby="compare-all-heading">
          <div className="ot-log-panel-head">
            <span id="compare-all-heading" className="ot-label-upper">
              Live 4-Mode Comparison ({flags.synthetic_users} users ·{" "}
              {formatProfileName(flags.profile)})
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
                  style={{
                    gridTemplateColumns:
                      "minmax(200px, 1.4fr) repeat(3, minmax(72px, 0.5fr)) auto",
                  }}
                >
                  <div className="ot-run-row-id">
                    <div
                      className={`ot-run-status-icon ${zeroDrops ? "" : "tone-fail"}`}
                      aria-hidden="true"
                    >
                      {zeroDrops ? "✓" : "!"}
                    </div>
                    <div className="ot-run-meta">
                      <span className="ot-run-id-text">{guide.label}</span>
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
                    <span
                      className={`ot-col-metric-val ${s.requests_failed > 0 ? "tone-fail" : ""}`}
                    >
                      {s.requests_failed}
                    </span>
                  </div>

                  <div className="ot-col-metric">
                    <span className="ot-col-metric-label">Unobserved</span>
                    <span
                      className={`ot-col-metric-val ${
                        s.requests_unobserved > 0 ? "tone-warn" : ""
                      }`}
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
