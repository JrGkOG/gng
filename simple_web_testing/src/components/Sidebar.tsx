import type { KeyboardEvent } from "react";
import type { DevHealth, Fetched, HealthStatus, ManualFlagState } from "../api";

export type TabId = "runs" | "switches" | "detail" | "results" | "guide";

export interface NavItemDef {
  id: TabId;
  label: string;
  count?: string;
}

interface SidebarProps {
  items: NavItemDef[];
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
  onOpenWelcome: () => void;
  health: Fetched<HealthStatus> | null;
  devHealth: Fetched<DevHealth> | null;
  flags: ManualFlagState;
}

function NavIcon({ id }: { id: TabId }) {
  switch (id) {
    case "runs":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <path
            d="M4 5.5 9 10l-5 4.5M11 5.5l5 4.5-5 4.5"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
    case "switches":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <rect x="2.5" y="5.5" width="15" height="9" rx="4.5" stroke="currentColor" strokeWidth="1.5" />
          <circle cx="12.5" cy="10" r="2.6" fill="currentColor" />
        </svg>
      );
    case "detail":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <circle cx="10" cy="10" r="6.5" stroke="currentColor" strokeWidth="1.5" strokeDasharray="3 2.5" />
          <circle cx="10" cy="10" r="2.5" fill="currentColor" />
        </svg>
      );
    case "results":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <path
            d="M3.5 14 7.5 9.5l3 2.5 5-6"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
    case "guide":
      return (
        <svg className="ot-nav-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true">
          <rect x="3" y="4" width="14" height="12" rx="2" stroke="currentColor" strokeWidth="1.5" />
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
  onOpenWelcome,
  health,
  devHealth,
  flags,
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

  return (
    <aside className="ot-sidebar" aria-label="Primary navigation">
      <div className="ot-sidebar-top">
        <button
          type="button"
          className="ot-sidebar-brand ot-sidebar-brand-btn"
          onClick={onOpenWelcome}
          title="Back to Welcome Page"
        >
          <div className="ot-brand-icon" aria-hidden="true">
            <svg width="15" height="15" viewBox="0 0 20 20" fill="none">
              <path
                d="M5 7 9 10l-4 3M10.5 13h4.5"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
          <div className="ot-brand-stack">
            <span className="ot-brand-name">Dr Doom</span>
            <span className="ot-brand-sub">Kubernetes Replay Engine</span>
          </div>
        </button>

        <div className="ot-sidebar-section">
          <div className="ot-sidebar-heading">Diagnostics &amp; Replay</div>
          <nav className="ot-sidebar-nav" role="tablist" aria-label="Dashboard views">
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
                  {item.count !== undefined && <span className="ot-nav-count">{item.count}</span>}
                </button>
              );
            })}
          </nav>
        </div>
      </div>

      <div className="ot-sidebar-footer" aria-label="Engine status">
        <div className="ot-sidebar-status-line">
          <span>dev-sandbox</span>
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              color: !flags.rehearsals_enabled
                ? "var(--rose)"
                : sandboxOnline
                  ? "var(--emerald)"
                  : "var(--amber)",
            }}
          >
            <span
              className={`ot-status-pip ${
                !flags.rehearsals_enabled ? "is-fail" : sandboxOnline ? "" : "is-warn"
              }`}
              aria-hidden="true"
            />
            {!flags.rehearsals_enabled
              ? "Gate Off"
              : sandboxOnline
                ? "Engine Online"
                : "Preview Mode"}
          </span>
        </div>

        <div className="ot-sidebar-health-box">
          <span>api :8000</span>
          <span style={{ color: apiOnline ? "var(--emerald)" : "var(--rose)" }}>
            {apiOnline ? `${health.latencyMs}ms` : "OFFLINE"}
          </span>
        </div>
      </div>
    </aside>
  );
}
