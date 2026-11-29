import { useEffect, useState } from "react";
import {
  formatModeShortName,
  type DevHealth,
  type Fetched,
  type HealthStatus,
  type ManualFlagState,
} from "../api";
import type { TabId } from "./Sidebar";

const CLOCK_FORMATTER = new Intl.DateTimeFormat(undefined, {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

interface TopBarProps {
  health: Fetched<HealthStatus> | null;
  devHealth: Fetched<DevHealth> | null;
  flags: ManualFlagState;
  autoPoll: boolean;
  onTogglePoll: () => void;
  onRefresh: () => void;
  onNavigate: (tab: TabId) => void;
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
  onNavigate,
  lastUpdated,
  anySynthetic,
}: TopBarProps) {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    let timerId = 0;
    const scheduleNextTick = () => {
      const delay = 1000 - (Date.now() % 1000) + 10;
      timerId = window.setTimeout(() => {
        setNow(new Date());
        scheduleNextTick();
      }, delay);
    };
    scheduleNextTick();
    return () => window.clearTimeout(timerId);
  }, []);

  const apiOnline = health?.ok === true;
  const sandboxOnline = devHealth?.ok === true;
  const clockLabel = CLOCK_FORMATTER.format(now);

  return (
    <header className="ot-topbar">
      <div className="ot-topbar-group">
        <button
          type="button"
          className="ot-context-pill"
          onClick={() => onNavigate("guide")}
          title="View :8000 and :8001 endpoint health"
        >
          <span
            className={`ot-status-pip ${apiOnline ? "" : "is-fail"}`}
            aria-hidden="true"
          />
          <span>local-dev</span>
          <span style={{ color: "var(--text-muted)" }}>//</span>
          <span style={{ color: "var(--text-secondary)" }}>
            :8000 {apiOnline ? `${health.latencyMs}ms` : "off"}
          </span>
        </button>

        <button
          type="button"
          className="ot-context-pill"
          onClick={() => onNavigate("switches")}
          title="Configure active shutdown strategy and feature switches"
        >
          <span
            className={`ot-status-pip ${
              !flags.rehearsals_enabled ? "is-fail" : sandboxOnline ? "" : "is-warn"
            }`}
            aria-hidden="true"
          />
          <span>{formatModeShortName(flags.shutdown_mode)}</span>
          <span style={{ color: "var(--text-muted)" }}>·</span>
          <span style={{ color: "var(--text-secondary)" }}>
            {flags.synthetic_users} users
          </span>
        </button>
      </div>

      <div className="ot-topbar-group">
        <div className="ot-status-strip" role="note" aria-label="Telemetry sync status">
          <span className="ot-status-pip" aria-hidden="true" />
          <span style={{ color: "var(--text-primary)" }}>Simulated</span>
          {anySynthetic && (
            <>
              <span style={{ color: "var(--text-muted)" }}>·</span>
              <span style={{ color: "var(--amber)" }}>Synthetic Data</span>
            </>
          )}
          <span style={{ color: "var(--text-muted)" }}>·</span>
          <time
            dateTime={now.toISOString()}
            style={{ color: "var(--emerald)", fontVariantNumeric: "tabular-nums" }}
            title={lastUpdated ? `Live clock · last API sync ${lastUpdated}` : "Live clock"}
          >
            {clockLabel}
          </time>
        </div>

        <span className="ot-divider-v" aria-hidden="true" />

        <button
          type="button"
          className="ot-btn ot-btn-sm"
          aria-pressed={autoPoll}
          onClick={onTogglePoll}
        >
          {autoPoll ? "Live Poll: On" : "Live Poll: Off"}
        </button>

        <button type="button" className="ot-btn ot-btn-sm" onClick={onRefresh}>
          Refresh
        </button>
      </div>
    </header>
  );
}
