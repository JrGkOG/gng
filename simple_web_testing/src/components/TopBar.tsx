import { useRef } from "react";
import type { KeyboardEvent } from "react";
import type { Fetched, HealthStatus } from "../api";

export type TabId = "overview" | "runs" | "results" | "guide";

export interface TabDef {
  id: TabId;
  label: string;
  count?: string;
}

interface TopBarProps {
  tabs: TabDef[];
  activeTab: TabId;
  onSelectTab: (id: TabId) => void;
  health: Fetched<HealthStatus> | null;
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
  autoPoll,
  onTogglePoll,
  onRefresh,
  lastUpdated,
  anySynthetic,
}: TopBarProps) {
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const handleKeyDown = (index: number, e: KeyboardEvent<HTMLButtonElement>) => {
    let nextIndex: number | null = null;
    if (e.key === "ArrowRight") nextIndex = (index + 1) % tabs.length;
    else if (e.key === "ArrowLeft") nextIndex = (index - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") nextIndex = 0;
    else if (e.key === "End") nextIndex = tabs.length - 1;

    if (nextIndex !== null) {
      e.preventDefault();
      const targetTab = tabs[nextIndex];
      onSelectTab(targetTab.id);
      const btn = tabRefs.current[nextIndex];
      if (btn) {
        btn.focus();
        btn.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }
  };

  return (
    <>
      <div className="dev-banner" role="note" aria-label="Development testing notice">
        <span>[DEV / TESTING UI] Neo-Brutalist Inspection Console — Connected to Shared FastAPI v1</span>
        <span className="mono">
          SIMULATED TRAFFIC · NOT REAL USERS{anySynthetic ? " · SYNTHETIC DATA PRESENT" : ""}
        </span>
      </div>

      <header className="nb-header">
        <div className="header-top">
          <div className="brand-block">
            <h1 id="main-heading" tabIndex={-1}>
              DR DOOM // SIMPLE WEB TESTING
            </h1>
            <p className="brand-sub">
              Clear, unembellished metrics inspector for Kubernetes graceful shutdown rollouts,
              Flagsmith C06 experiments, and replay evidence.
            </p>
          </div>

          <div className="header-controls">
            {health === null ? (
              <span className="nb-badge">[...] Checking API</span>
            ) : health.ok ? (
              <span className="nb-badge nb-badge--ok">
                [OK] API Online ({health.latencyMs} ms)
              </span>
            ) : (
              <span className="nb-badge nb-badge--fail">
                [ERR] API Offline
              </span>
            )}

            <button
              type="button"
              className={`nb-btn ${autoPoll ? "nb-btn--active" : ""}`}
              aria-pressed={autoPoll}
              onClick={onTogglePoll}
            >
              Auto-Poll (3s): {autoPoll ? "ON" : "OFF"}
            </button>

            <button type="button" className="nb-btn nb-btn--primary" onClick={onRefresh}>
              Refresh Now
            </button>

            {lastUpdated && (
              <span className="nb-badge" title="Last successful poll">
                Updated: {lastUpdated}
              </span>
            )}
          </div>
        </div>

        <div className="nb-tablist" role="tablist" aria-label="Dashboard sections">
          {tabs.map((tab, idx) => {
            const selected = tab.id === activeTab;
            return (
              <button
                key={tab.id}
                ref={(el) => {
                  tabRefs.current[idx] = el;
                }}
                type="button"
                role="tab"
                id={`tab-${tab.id}`}
                className="nb-tab"
                aria-selected={selected}
                tabIndex={selected ? 0 : -1}
                onClick={() => {
                  onSelectTab(tab.id);
                  tabRefs.current[idx]?.scrollIntoView({ block: "nearest", inline: "nearest" });
                }}
                onKeyDown={(e) => handleKeyDown(idx, e)}
              >
                {tab.label}
                {tab.count ? ` (${tab.count})` : ""}
              </button>
            );
          })}
        </div>
      </header>
    </>
  );
}
