import type { KeyboardEvent } from "react";
import type { DevHealth, Fetched, HealthStatus } from "../api";

export type TabId = "switches" | "runs" | "results" | "guide";

export interface TabDef {
  id: TabId;
  label: string;
  count?: string;
}

interface TopBarProps {
  tabs: TabDef[];
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
  health: Fetched<HealthStatus> | null;
  devHealth: Fetched<DevHealth> | null;
  autoPoll: boolean;
  onTogglePoll: () => void;
  onRefresh: () => void;
  lastUpdated: string | null;
  anySynthetic: boolean;
}

export default function TopBar({
  tabs,
  activeTab,
  onSelectTab,
  health,
  devHealth,
  autoPoll,
  onTogglePoll,
  onRefresh,
  lastUpdated,
  anySynthetic,
}: TopBarProps) {
  const handleKeyDown = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let next = -1;
    if (e.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (e.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    else return;

    e.preventDefault();
    const targetTab = tabs[next];
    onSelectTab(targetTab.id);
    const el = document.getElementById(`tab-${targetTab.id}`);
    el?.focus();
  };

  const apiOnline = health?.ok === true;
  const sandboxOnline = devHealth?.ok === true;

  return (
    <header className="nb-header">
      <div className="nb-banner-strip" role="note">
        <span>DEV / TESTING UI · SIMULATED TRAFFIC · NO FLAGSMITH KEYS IN BROWSER</span>
        <span className="nb-banner-tags">
          {anySynthetic && <span className="nb-badge nb-badge-warn">SYNTHETIC FIXTURES LOADED</span>}
          <span className={`nb-badge ${apiOnline ? "nb-badge-ok" : "nb-badge-fail"}`}>
            {apiOnline
              ? `API :8000 ON (${health.latencyMs}ms)`
              : health
                ? "API :8000 OFF"
                : "API :8000 ..."}
          </span>
          <span className={`nb-badge ${sandboxOnline ? "nb-badge-ok" : "nb-badge-warn"}`}>
            {sandboxOnline ? "SWITCHES :8001 LIVE" : "SWITCHES PREVIEW"}
          </span>
        </span>
      </div>

      <div className="nb-header-main">
        <div className="nb-brand">
          <h1 className="nb-title">DR DOOM // SIMPLE TESTING UI</h1>
          <p className="nb-subtitle">
            Flip shutdown feature flags manually, watch saved vs dropped requests live, and inspect
            rollout evidence in plain English.
          </p>
        </div>

        <div className="nb-controls">
          <button
            type="button"
            className={`nb-btn ${autoPoll ? "nb-btn-primary" : ""}`}
            aria-pressed={autoPoll}
            onClick={onTogglePoll}
          >
            {autoPoll ? "Auto-Poll: ON" : "Auto-Poll: OFF"}
          </button>
          <button type="button" className="nb-btn" onClick={onRefresh}>
            Refresh
          </button>
          {lastUpdated && (
            <span className="nb-badge" title="Last successful sync">
              Synced {lastUpdated}
            </span>
          )}
        </div>
      </div>

      <nav className="nb-tabs" role="tablist" aria-label="Dashboard sections">
        {tabs.map((tab, idx) => {
          const isSelected = tab.id === activeTab;
          return (
            <button
              key={tab.id}
              id={`tab-${tab.id}`}
              type="button"
              role="tab"
              aria-selected={isSelected}
              tabIndex={isSelected ? 0 : -1}
              className="nb-tab"
              onClick={() => onSelectTab(tab.id)}
              onKeyDown={(e) => handleKeyDown(e, idx)}
            >
              <span>{tab.label}</span>
              {tab.count !== undefined && <span className="nb-tab-count">{tab.count}</span>}
            </button>
          );
        })}
      </nav>
    </header>
  );
}
