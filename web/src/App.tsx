import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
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
  type ShutdownModeName,
} from "./api";
import ResultsPanel from "./components/ResultsPanel";
import RunDetailPanel from "./components/RunDetailPanel";
import RunsListPanel from "./components/RunsListPanel";
import Sidebar, { type NavItemDef, type TabId } from "./components/Sidebar";
import SystemGuidePanel from "./components/SystemGuidePanel";
import TopBar from "./components/TopBar";
import WelcomePage from "./components/WelcomePage";

const POLL_INTERVAL_MS = 4000;

const TAB_TITLES: Record<TabId, string> = {
  runs: "Rollout Runs | Dr Doom",
  detail: "Run Lifecycle | Dr Doom",
  results: "Strategy Benchmarks | Dr Doom",
  guide: "System & API | Dr Doom",
};

const TAB_IDS: TabId[] = ["runs", "detail", "results", "guide"];

export default function App() {
  const [inEngine, setInEngine] = useState(false);
  const [activeTab, setActiveTab] = useState<TabId>("runs");
  const [initialRunStrategy, setInitialRunStrategy] = useState<"all" | ShutdownModeName>("all");
  const [autoPoll, setAutoPoll] = useState(true);
  const [health, setHealth] = useState<Fetched<HealthStatus> | null>(null);
  const [runsResult, setRunsResult] = useState<Fetched<RunList> | null>(null);
  const [results, setResults] = useState<Fetched<Results> | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [runDetail, setRunDetail] = useState<Fetched<RunRecord> | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const panelRefs = useRef<Record<TabId, HTMLDivElement | null>>({
    runs: null,
    detail: null,
    results: null,
    guide: null,
  });

  useEffect(() => {
    document.title = inEngine
      ? TAB_TITLES[activeTab]
      : "Dr Doom | Kubernetes Rollout Rehearsal Engine";
  }, [inEngine, activeTab]);

  useEffect(() => {
    if (!inEngine) return;
    const cleanups: (() => void)[] = [];
    TAB_IDS.forEach((tabId) => {
      const node = panelRefs.current[tabId];
      if (!node) return;
      const handler = () => setActiveTab(tabId);
      node.addEventListener("beforematch", handler);
      cleanups.push(() => node.removeEventListener("beforematch", handler));
    });
    return () => cleanups.forEach((fn) => fn());
  }, [inEngine]);

  const refreshCore = useCallback(async () => {
    const [h, rList, res] = await Promise.all([getHealth(), getRuns(), getResults()]);
    setHealth(h);
    setRunsResult(rList);
    setResults(res);
    if (h.ok || rList.ok || res.ok) {
      setLastUpdated(new Date().toLocaleTimeString());
    }
  }, []);

  const runs = useMemo(() => (runsResult?.ok ? runsResult.data.runs : []), [runsResult]);

  useEffect(() => {
    if (runs.length === 0) return;
    setSelectedRunId((prev) => {
      if (prev && runs.some((item) => item.run_id === prev)) return prev;
      return runs[0].run_id;
    });
  }, [runs]);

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
    setActiveTab("detail");
  };

  const runViewTransition = useCallback((update: () => void, focusSelector: string) => {
    const shiftFocus = () => {
      window.scrollTo({ top: 0, behavior: "auto" });
      document.querySelector<HTMLElement>(focusSelector)?.focus({ preventScroll: true });
    };

    const doc = document as Document & {
      startViewTransition?: (cb: () => void) => { finished: Promise<void> };
    };

    if (!doc.startViewTransition) {
      flushSync(update);
      shiftFocus();
      return;
    }

    const transition = doc.startViewTransition(() => {
      flushSync(update);
    });
    void transition.finished.finally(shiftFocus);
  }, []);

  const handleEnterEngine = useCallback(
    (targetTab: TabId = "runs", filterMode?: ShutdownModeName) => {
      runViewTransition(() => {
        setInitialRunStrategy(filterMode ?? "all");
        setActiveTab(targetTab);
        setInEngine(true);
      }, "#main-content");
    },
    [runViewTransition],
  );

  const handleOpenWelcome = useCallback(() => {
    runViewTransition(() => {
      setInEngine(false);
    }, "#welcome-hero");
  }, [runViewTransition]);

  const envCount = results?.ok ? results.data.environments.length : 0;
  const measuredCount = useMemo(() => runs.filter((r) => !r.synthetic).length, [runs]);
  const anySynthetic =
    runs.some((r) => r.synthetic) || (results?.ok ? results.data.synthetic : false);

  const navItems: NavItemDef[] = [
    { id: "runs", label: "Rollout Runs", count: String(runs.length) },
    { id: "detail", label: "Run Lifecycle" },
    {
      id: "results",
      label: "Strategy Benchmarks",
      count: envCount > 0 ? String(envCount) : undefined,
    },
    { id: "guide", label: "System & API" },
  ];

  const panelHiddenAttr = (id: TabId) =>
    activeTab === id ? undefined : ("until-found" as unknown as boolean);

  if (!inEngine) {
    return (
      <WelcomePage
        runs={runs}
        runsFetch={runsResult}
        results={results}
        health={health}
        onEnterEngine={handleEnterEngine}
      />
    );
  }

  return (
    <div className="ot-shell">
      <a href="#main-content" className="skip-link visually-hidden">
        Skip to main content
      </a>

      <Sidebar
        items={navItems}
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        onOpenWelcome={handleOpenWelcome}
        health={health}
      />

      <div className="ot-workspace">
        <TopBar
          health={health}
          runsResult={runsResult}
          autoPoll={autoPoll}
          onTogglePoll={() => setAutoPoll((v) => !v)}
          onRefresh={handleManualRefresh}
          onNavigate={setActiveTab}
          lastUpdated={lastUpdated}
          anySynthetic={anySynthetic}
          measuredCount={measuredCount}
        />

        <main id="main-content" tabIndex={-1} className="ot-main">
          <div
            ref={(el) => {
              panelRefs.current.runs = el;
            }}
            role="tabpanel"
            aria-labelledby="tab-runs"
            hidden={panelHiddenAttr("runs")}
          >
            <RunsListPanel
              runsResult={runsResult}
              runs={runs}
              selectedRunId={selectedRunId}
              initialStrategyFilter={initialRunStrategy}
              /* Mount Area D's FlagsmithLivePanel here once GET /api/v1/flagsmith lands */
              flagsmithSlot={null}
              onInspectRun={handleInspectRun}
              onOpenResults={() => setActiveTab("results")}
              onRefresh={handleManualRefresh}
            />
          </div>

          <div
            ref={(el) => {
              panelRefs.current.detail = el;
            }}
            role="tabpanel"
            aria-labelledby="tab-detail"
            hidden={panelHiddenAttr("detail")}
          >
            <RunDetailPanel
              runs={runs}
              selectedRunId={selectedRunId}
              onSelectRun={setSelectedRunId}
              runDetail={runDetail}
              onBackToList={() => setActiveTab("runs")}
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
            <ResultsPanel
              runs={runs}
              results={results}
              onBackToRuns={() => setActiveTab("runs")}
              onInspectRun={handleInspectRun}
            />
          </div>

          <div
            ref={(el) => {
              panelRefs.current.guide = el;
            }}
            role="tabpanel"
            aria-labelledby="tab-guide"
            hidden={panelHiddenAttr("guide")}
          >
            <SystemGuidePanel
              health={health}
              runs={runsResult}
              results={results}
              onBackToRuns={() => setActiveTab("runs")}
            />
          </div>
        </main>

        <footer className="ot-footer">
          <span>
            Dr Doom — Observed failure &rarr; bounded reproducer &rarr; tested settings &rarr; CI
          </span>
          <span>Read-Only UI · /api &rarr; :8000 · Zero Flagsmith Keys in Browser</span>
        </footer>
      </div>
    </div>
  );
}
