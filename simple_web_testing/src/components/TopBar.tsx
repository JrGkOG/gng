import type { DevHealth, Fetched, HealthStatus, ManualFlagState } from "../api";

interface TopBarProps {
  health: Fetched<HealthStatus> | null;
  devHealth: Fetched<DevHealth> | null;
  flags: ManualFlagState;
  autoPoll: boolean;
  onTogglePoll: () => void;
  onRefresh: () => void;
  onQuickTrigger: () => void;
  quickBusy: boolean;
  lastUpdated: string | null;
  anySynthetic: boolean;
}

export default function TopBar({
  health,
  devHealth,
  flags,
  autoPoll,
  onTogglePoll,
  onRefresh,
  onQuickTrigger,
  quickBusy,
  lastUpdated,
  anySynthetic,
}: TopBarProps) {
  const apiOnline = health?.ok === true;
  const sandboxOnline = devHealth?.ok === true;

  return (
    <header className="ot-topbar">
      <div className="ot-topbar-left">
        <div className="ot-brand-mark">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <rect
              x="2"
              y="2"
              width="20"
              height="20"
              rx="4"
              fill="#11171C"
              stroke="#00FF87"
              strokeWidth="1.6"
            />
            <path
              d="M6.5 14.5 10 9.5l3 3.2L17.5 8"
              stroke="#00FF87"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <circle cx="17.5" cy="8" r="1.8" fill="#38BDF8" />
          </svg>
          <h1 className="ot-brand-title">Dr Doom</h1>
          <span className="ot-badge ot-badge-cyan">DEV SANDBOX</span>
        </div>

        <div className="ot-topbar-telemetry" role="note" aria-label="Environment telemetry badges">
          <span className="ot-badge ot-badge-ok">
            <span className="ot-pulse-dot" aria-hidden="true" />
            SIMULATED TRAFFIC
          </span>
          {anySynthetic && <span className="ot-badge ot-badge-warn">SYNTHETIC FIXTURES</span>}
          <span className={`ot-badge ${apiOnline ? "ot-badge-ok" : "ot-badge-fail"}`}>
            API :8000 {apiOnline ? `${health.latencyMs}ms` : health ? "OFF" : "..."}
          </span>
          <span className={`ot-badge ${sandboxOnline ? "ot-badge-cyan" : "ot-badge-warn"}`}>
            SWITCHES :8001 {sandboxOnline ? "LIVE" : "PREVIEW"}
          </span>
        </div>
      </div>

      <div className="ot-topbar-right">
        <button
          type="button"
          className="ot-btn"
          aria-pressed={autoPoll}
          onClick={onTogglePoll}
        >
          {autoPoll ? "Auto-Poll: ON" : "Auto-Poll: OFF"}
        </button>
        <button type="button" className="ot-btn" onClick={onRefresh}>
          Refresh
        </button>
        {lastUpdated && (
          <span className="ot-badge" title="Last successful sync">
            {lastUpdated}
          </span>
        )}
        <button
          type="button"
          className="ot-btn ot-btn-primary"
          disabled={quickBusy}
          onClick={onQuickTrigger}
          title={`Run live local rollout under ${flags.shutdown_mode}`}
        >
          {quickBusy ? "Running..." : `Run (${flags.shutdown_mode})`}
        </button>
      </div>
    </header>
  );
}
