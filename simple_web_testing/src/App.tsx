import { useCallback, useEffect, useRef, useState } from "react";
import {
  getHealth,
  getResults,
  getRun,
  getRuns,
  type Fetched,
  type HealthStatus,
  type Results,
  type RunList,
  type RunRecord,
} from "./api";
import OverviewPanel from "./components/OverviewPanel";
import ResultsPanel from "./components/ResultsPanel";
import RunsPanel from "./components/RunsPanel";
import SystemGuidePanel from "./components/SystemGuidePanel";
import TopBar, { type TabDef, type TabId } from "./components/TopBar";

const POLL_INTERVAL_MS = 3000;

const TAB_TITLES: Record<TabId, string> = {
  overview: "Overview | Simple Testing UI | Dr Doom",
  runs: "Runs & Metrics | Simple Testing UI | Dr Doom",
  results: "Experiment Results | Simple Testing UI | Dr Doom",
  guide: "What We Built & Guide | Simple Testing UI | Dr Doom",
};

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>("overview");
  const [autoPoll, setAutoPoll] = useState(true);
  const [health, setHealth] = useState<Fetched<HealthStatus> | null>(null);
  const [runs, setRuns] = useState<Fetched<RunList> | null>(null);
  const [results, setResults] = useState<Fetched<Results> | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [runDetail, setRunDetail] = useState<Fetched<RunRecord> | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const panelRefs = useRef<Record<TabId, HTMLDivElement | null>>({
    overview: null,
    runs: null,
    results: null,
    guide: null,
  });

  // Update SPA document title on tab switches (WCAG 2.4.2)
  useEffect(() => {
    document.title = TAB_TITLES[activeTab];
  }, [activeTab]);

  // Sync tab selection when browser find-in-page reveals a hidden="until-found" panel
  useEffect(() => {
    const cleanups: (() => void)[] = [];
    (["overview", "runs", "results", "guide"] as TabId[]).forEach((tabId) => {
      const node = panelRefs.current[tabId];
      if (!node) return;
      const handler = () => setActiveTab(tabId);
      node.addEventListener("beforematch", handler);
      cleanups.push(() => node.removeEventListener("beforematch", handler));
    });
    return () => cleanups.forEach((fn) => fn());
  }, []);

  const refreshCore = useCallback(async () => {
    const [h, rList, res] = await Promise.all([getHealth(), getRuns(), getResults()]);
    setHealth(h);
    setRuns(rList);
    setResults(res);
    if (h.ok || rList.ok || res.ok) {
      setLastUpdated(new Date().toLocaleTimeString());
    }
    if (rList.ok && rList.data.runs.length > 0) {
      setSelectedRunId((prev) => {
        if (prev && rList.data.runs.some((item) => item.run_id === prev)) return prev;
        return rList.data.runs[0].run_id;
      });
    }
  }, []);

  const refreshSelectedRun = useCallback(async (runId: string | null) => {
    if (!runId) {
      setRunDetail(null);
      return;
    }
    const detail = await getRun(runId);
    setRunDetail(detail);
  }, []);

  useEffect(() => {
    void refreshCore();
  }, [refreshCore]);

  useEffect(() => {
    void refreshSelectedRun(selectedRunId);
  }, [selectedRunId, refreshSelectedRun]);

  useEffect(() => {
    if (!autoPoll) return;
    const timer = window.setInterval(() => {
      void refreshCore();
      if (selectedRunId) void refreshSelectedRun(selectedRunId);
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [autoPoll, refreshCore, refreshSelectedRun, selectedRunId]);

  const handleManualRefresh = () => {
    void refreshCore();
    if (selectedRunId) void refreshSelectedRun(selectedRunId);
  };

  const handleInspectRun = (runId: string) => {
    setSelectedRunId(runId);
    setActiveTab("runs");
  };

  const runList = runs?.ok ? runs.data.runs : [];
  const envCount = results?.ok ? results.data.environments.length : 0;
  const anySynthetic =
    runList.some((r) => r.synthetic) || (results?.ok ? results.data.synthetic : false);

  const tabs: TabDef[] = [
    { id: "overview", label: "Overview" },
    { id: "runs", label: "Runs & Metrics", count: String(runList.length) },
    { id: "results", label: "Experiment Results", count: String(envCount) },
    { id: "guide", label: "What We Built & Guide" },
  ];

  // Use hidden="until-found" on inactive panels; browsers without support treat it as boolean hidden
  const panelHiddenAttr = (id: TabId) =>
    activeTab === id ? undefined : ("until-found" as unknown as boolean);

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link visually-hidden">
        Skip to main content
      </a>

      <TopBar
        tabs={tabs}
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        health={health}
        autoPoll={autoPoll}
        onTogglePoll={() => setAutoPoll((v) => !v)}
        onRefresh={handleManualRefresh}
        lastUpdated={lastUpdated}
        anySynthetic={anySynthetic}
      />

      <main id="main-content" tabIndex={-1} className="nb-panels-grid">
        <div
          ref={(el) => {
            panelRefs.current.overview = el;
          }}
          role="tabpanel"
          aria-labelledby="tab-overview"
          hidden={panelHiddenAttr("overview")}
        >
          <OverviewPanel
            health={health}
            runs={runs}
            results={results}
            onInspectRun={handleInspectRun}
            onOpenResults={() => setActiveTab("results")}
            onOpenGuide={() => setActiveTab("guide")}
          />
        </div>

        <div
          ref={(el) => {
            panelRefs.current.runs = el;
          }}
          role="tabpanel"
          aria-labelledby="tab-runs"
          hidden={panelHiddenAttr("runs")}
        >
          <RunsPanel
            runs={runList}
            selectedRunId={selectedRunId}
            onSelectRun={setSelectedRunId}
            runDetail={runDetail}
          />
        </div>

        <div
          ref={(el) => {
            panelRefs.current.results = el;
          }}
          role="tabpanel"
          aria-labelledby="tab-results"
          hidden={panelHiddenAttr("results")}
        >
          <ResultsPanel results={results} />
        </div>

        <div
          ref={(el) => {
            panelRefs.current.guide = el;
          }}
          role="tabpanel"
          aria-labelledby="tab-guide"
          hidden={panelHiddenAttr("guide")}
        >
          <SystemGuidePanel />
        </div>
      </main>

      <footer className="nb-footer">
        <span>Dr Doom — Simple Web Testing UI (Development Use Only · No Flagsmith Keys in Browser)</span>
        <span>Backend Proxy: /api &amp; /health &rarr; FastAPI :8000</span>
      </footer>
    </div>
  );
}
