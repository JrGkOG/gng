import type { KeyboardEvent } from "react";
import {
  formatPct,
  type DevHealth,
  type Fetched,
  type HealthStatus,
  type ManualFlagState,
  type RunsTelemetryAggregate,
} from "../api";

export type TabId = "switches" | "runs" | "detail" | "results" | "guide";

export interface NavItemDef {
  id: TabId;
  label: string;
  badgeText?: string;
  badgeTone?: "ok" | "cyan" | "warn" | "fail" | "neutral";
}

interface SidebarProps {
  items: NavItemDef[];
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
  health: Fetched<HealthStatus> | null;
  devHealth: Fetched<DevHealth> | null;
  flags: ManualFlagState;
  aggregate: RunsTelemetryAggregate;
}

function NavIcon({ id }: { id: TabId }) {
  switch (id) {
    case "switches":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <rect x="2" y="5" width="16" height="10" rx="5" stroke="currentColor" strokeWidth="1.6" />
          <circle cx="13" cy="10" r="3" fill="currentColor" />
        </svg>
      );
    case "runs":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <path
            d="M3 5h14M3 10h14M3 15h9"
            stroke="currentColor"
            strokeWidth="1.7"
            strokeLinecap="round"
          />
        </svg>
      );
    case "detail":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <path
            d="M2.5 13.5 6.5 9l3.5 3 4-5.5 3.5 2.5"
            stroke="currentColor"
            strokeWidth="1.7"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
    case "results":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <path
            d="M4 16V10M10 16V4M16 16V7"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
          />
        </svg>
      );
    case "guide":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <rect x="3" y="4" width="14" height="12" rx="2" stroke="currentColor" strokeWidth="1.6" />
          <path
            d="M6.5 8.5 9 10.5l-2.5 2M10.5 12.5h3"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
  }
}

export default function Sidebar({
  items,
  activeTab,
  onSelectTab,
  health,
  devHealth,
  flags,
  aggregate,
}: SidebarProps) {
  const handleKeyDown = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let next = -1;
    if (e.key === "ArrowDown" || e.key === "ArrowRight") next = (index + 1) % items.length;
    else if (e.key === "ArrowUp" || e.key === "ArrowLeft")
      next = (index - 1 + items.length) % items.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = items.length - 1;
    else return;

    e.preventDefault();
    const target = items[next];
    onSelectTab(target.id);
    document.getElementById(`tab-${target.id}`)?.focus();
  };

  const sandboxOnline = devHealth?.ok === true;
  const apiOnline = health?.ok === true;
  const gateOpen = flags.rehearsals_enabled;
  const survivalPct =
    aggregate.requestSurvivalRate !== null ? Math.round(aggregate.requestSurvivalRate * 100) : 0;

  return (
    <aside className="ot-sidebar" aria-label="Dr Doom Navigation">
      <div className="ot-sidebar-top">
        <div className="ot-sidebar-brand">
          <div className="ot-sidebar-brand-left">
            <span
              className={`ot-pulse-dot ${!gateOpen ? "is-fail" : sandboxOnline ? "" : "is-warn"}`}
              aria-hidden="true"
            />
            <span className="ot-label-sm">CHAOS ENGINE</span>
          </div>
          <span
            className={`ot-badge ${
              !gateOpen ? "ot-badge-fail" : sandboxOnline ? "ot-badge-cyan" : "ot-badge-warn"
            }`}
          >
            {!gateOpen ? "GATE OFF" : sandboxOnline ? "ACTIVE" : "PREVIEW"}
          </span>
        </div>

        <div className="ot-target-box">
          <span className="ot-label-sm">ACTIVE STRATEGY FLAG</span>
          <div className="ot-target-row">
            <span>{flags.shutdown_mode}</span>
            <span className="ot-badge ot-badge-ok">rev {flags.revision}</span>
          </div>
          <span className="ot-target-sub">
            {flags.profile} · :8001 {sandboxOnline ? "live" : "off"} · :8000{" "}
            {apiOnline ? "live" : "off"}
          </span>
        </div>

        <nav className="ot-sidebar-nav" role="tablist" aria-label="Telemetry views">
          {items.map((item, idx) => {
            const isSelected = item.id === activeTab;
            return (
              <button
                key={item.id}
                id={`tab-${item.id}`}
                type="button"
                role="tab"
                aria-selected={isSelected}
                tabIndex={isSelected ? 0 : -1}
                className="ot-nav-btn"
                onClick={() => onSelectTab(item.id)}
                onKeyDown={(e) => handleKeyDown(e, idx)}
              >
                <span className="ot-nav-btn-left">
                  <NavIcon id={item.id} />
                  <span className="ot-nav-label">{item.label}</span>
                </span>
                {item.badgeText !== undefined && (
                  <span
                    className={`ot-nav-pill ${
                      item.badgeTone && item.badgeTone !== "neutral"
                        ? `tone-${item.badgeTone}`
                        : ""
                    }`}
                  >
                    {item.badgeText}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      <div className="ot-sidebar-footer" aria-label="Loaded telemetry summary">
        <div className="ot-sidebar-stat-row">
          <span className="ot-label-sm">LOADED SURVIVAL</span>
          <span
            className="mono"
            style={{
              fontSize: "12px",
              fontWeight: 700,
              color:
                aggregate.requestSurvivalRate === null
                  ? "var(--text-muted)"
                  : aggregate.totalFailed === 0
                    ? "var(--emerald)"
                    : "var(--amber-bright)",
            }}
          >
            {aggregate.requestSurvivalRate !== null
              ? formatPct(aggregate.requestSurvivalRate)
              : "N/A"}
          </span>
        </div>
        <div
          className="ot-meter-track"
          role="img"
          aria-label={
            aggregate.totalRequests > 0
              ? `${survivalPct}% of ${aggregate.totalRequests} loaded requests completed cleanly`
              : "No requests loaded yet"
          }
        >
          <div
            className={`ot-meter-fill ${
              aggregate.totalFailed > 0 ? "tone-warn" : ""
            }`}
            style={{ inlineSize: `${survivalPct}%` }}
          />
        </div>
        <div className="ot-sidebar-stat-row">
          <span className="ot-label-sm">API :8000 SYNC</span>
          <span className="mono" style={{ fontSize: "11px", color: "var(--text-primary)" }}>
            {apiOnline ? `${health.latencyMs} ms` : "OFFLINE"}
          </span>
        </div>
        <div className="ot-sidebar-stat-row">
          <span className="ot-label-sm">REQUESTS LOADED</span>
          <span className="mono" style={{ fontSize: "11px", color: "var(--text-secondary)" }}>
            {aggregate.totalCompleted}/{aggregate.totalRequests} ok
          </span>
        </div>
      </div>
    </aside>
  );
}
