import { useEffect, useState } from "react";
import type { Fetched, HealthStatus, RunList } from "../api";
import type { TabId } from "./Sidebar";

const CLOCK_FORMATTER = new Intl.DateTimeFormat(undefined, {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

interface TopBarProps {
  health: Fetched<HealthStatus> | null;
  runsResult: Fetched<RunList> | null;
  autoPoll: boolean;
  onTogglePoll: () => void;
  onRefresh: () => void;
  onNavigate: (tab: TabId) => void;
  lastUpdated: string | null;
  anySynthetic: boolean;
  measuredCount: number;
}

export default function TopBar({
  health,
  runsResult,
  autoPoll,
  onTogglePoll,
  onRefresh,
  onNavigate,
  lastUpdated,
  anySynthetic,
  measuredCount,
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

  const apiOnline = health?.ok === true || runsResult?.ok === true;
  const latencyMs = health?.ok ? health.latencyMs : runsResult?.ok ? runsResult.latencyMs : null;
  const clockLabel = CLOCK_FORMATTER.format(now);

  return (
    <header className="ot-topbar">
      <div className="ot-topbar-group">
        <button
          type="button"
          className="ot-context-pill"
          onClick={() => onNavigate("guide")}
          title="Inspect FastAPI v1 endpoint health"
        >
          <span
            className={`ot-status-pip ${apiOnline ? "" : "is-fail"}`}
            aria-hidden="true"
          />
          <span>api v1</span>
          <span style={{ color: "var(--text-muted)" }}>//</span>
          <span style={{ color: "var(--text-secondary)" }}>
            {apiOnline ? `:8000 (${latencyMs ?? 0}ms)` : "unreachable"}
          </span>
        </button>

        <button
          type="button"
          className="ot-context-pill"
          onClick={() => onNavigate("results")}
          title="View C06 strategy evaluation and full breakdown"
        >
          <span className="ot-status-pip" aria-hidden="true" />
          <span>read-only</span>
          <span style={{ color: "var(--text-muted)" }}>·</span>
          <span style={{ color: "var(--text-secondary)" }}>
            {measuredCount > 0 ? `${measuredCount} measured` : "no keys in browser"}
          </span>
        </button>
      </div>

      <div className="ot-topbar-group">
        <div className="ot-status-strip" role="note" aria-label="Telemetry evidence status">
          <span className="ot-status-pip" aria-hidden="true" />
          <span style={{ color: "var(--text-primary)" }}>Simulated Traffic</span>
          {anySynthetic ? (
            <>
              <span style={{ color: "var(--text-muted)" }}>·</span>
              <span style={{ color: "var(--amber)" }}>Synthetic Fixture</span>
            </>
          ) : measuredCount > 0 ? (
            <>
              <span style={{ color: "var(--text-muted)" }}>·</span>
              <span style={{ color: "var(--emerald)" }}>Measured</span>
            </>
          ) : null}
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
