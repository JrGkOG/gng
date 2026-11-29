import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import {
  formatModeName,
  formatProfileName,
  getDevHealth,
  getHealth,
  getManualFlags,
  getResults,
  getRun,
  getRuns,
  getSandboxRuns,
  triggerCompareAll,
  triggerSandboxRun,
  updateManualFlags,
  type DevHealth,
  type Fetched,
  type HealthStatus,
  type ManualFlagState,
  type Results,
  type RunList,
  type RunRecord,
  type RunSummary,
  type ShutdownModeName,
} from "./api";
import FeatureControlPanel from "./components/FeatureControlPanel";
import ResultsPanel from "./components/ResultsPanel";
import RunDetailPanel from "./components/RunDetailPanel";
import RunsListPanel, { type CombinedRunItem } from "./components/RunsListPanel";
import Sidebar, { type NavItemDef, type TabId } from "./components/Sidebar";
import SystemGuidePanel from "./components/SystemGuidePanel";
import TopBar from "./components/TopBar";
import WelcomePage from "./components/WelcomePage";

const POLL_INTERVAL_MS = 4000;

const DEFAULT_FLAGS: ManualFlagState = {
  rehearsals_enabled: true,
  shutdown_mode: "sleep_then_drain",
  prestop_sleep_seconds: 12,
  drain_timeout_seconds: 25,
  profile: "long_requests",
  synthetic_users: 24,
  concurrency: 24,
  slow_request_pct: 25,
  revision: 1,
  updated_at: new Date().toISOString(),
};

const TAB_TITLES: Record<TabId, string> = {
  runs: "Rollout Runs | Dr Doom",
  switches: "Feature Switches | Dr Doom",
  detail: "Run Lifecycle | Dr Doom",
  results: "Strategy Benchmarks | Dr Doom",
  guide: "System & API | Dr Doom",
};

const TAB_IDS: TabId[] = ["runs", "switches", "detail", "results", "guide"];

function summarizeRecord(record: RunRecord): RunSummary {
  return {
    run_id: record.run_id,
    state: record.state,
    profile: record.profile,
    synthetic: record.synthetic,
    assigned_mode: record.assignment.assigned_mode,
    requests_total: record.requests.length,
    requests_completed: record.requests.filter((r) => r.outcome === "completed").length,
    requests_failed: record.requests.filter((r) => r.outcome === "failed").length,
    requests_unobserved: record.requests.filter((r) => r.outcome === "unobserved").length,
  };
}

export default function App() {
  const [inEngine, setInEngine] = useState(false);
  const [activeTab, setActiveTab] = useState<TabId>("runs");
  const [autoPoll, setAutoPoll] = useState(true);
  const [health, setHealth] = useState<Fetched<HealthStatus> | null>(null);
  const [devHealth, setDevHealth] = useState<Fetched<DevHealth> | null>(null);
  const [flags, setFlags] = useState<ManualFlagState>(DEFAULT_FLAGS);
  const [runs, setRuns] = useState<Fetched<RunList> | null>(null);
  const [results, setResults] = useState<Fetched<Results> | null>(null);
  const [sandboxRecords, setSandboxRecords] = useState<Record<string, RunRecord>>({});
  const [sandboxSummaries, setSandboxSummaries] = useState<RunSummary[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [sharedRunDetail, setSharedRunDetail] = useState<Fetched<RunRecord> | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [quickBusy, setQuickBusy] = useState<"single" | "compare" | null>(null);
  const [globalNotice, setGlobalNotice] = useState<{
    tone: "ok" | "warn" | "fail" | "info";
    text: string;
  } | null>(null);

  const panelRefs = useRef<Record<TabId, HTMLDivElement | null>>({
    runs: null,
    switches: null,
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
    const [h, dh, rList, res, flagRes, sbRuns] = await Promise.all([
      getHealth(),
      getDevHealth(),
      getRuns(),
      getResults(),
      getManualFlags(),
      getSandboxRuns(),
    ]);
    setHealth(h);
    setDevHealth(dh);
    setRuns(rList);
    setResults(res);
    if (flagRes.ok) {
      setFlags({ ...DEFAULT_FLAGS, ...flagRes.data });
    }
    if (sbRuns.ok) {
      setSandboxSummaries(sbRuns.data.runs);
      setSandboxRecords((prev) => ({ ...prev, ...sbRuns.data.records }));
    }
    if (h.ok || dh.ok || rList.ok || res.ok) {
      setLastUpdated(new Date().toLocaleTimeString());
    }
  }, []);

  const combinedRuns = useMemo<CombinedRunItem[]>(() => {
    const sbItems: CombinedRunItem[] = sandboxSummaries.map((r) => ({
      ...r,
      origin: "dev_sandbox",
    }));
    const sharedItems: CombinedRunItem[] = (runs?.ok ? runs.data.runs : []).map((r) => ({
      ...r,
      origin: "shared_api",
    }));
    const seen = new Set<string>();
    const merged: CombinedRunItem[] = [];
    for (const item of [...sbItems, ...sharedItems]) {
      if (seen.has(item.run_id)) continue;
      seen.add(item.run_id);
      merged.push(item);
    }
    return merged;
  }, [sandboxSummaries, runs]);

  useEffect(() => {
    if (combinedRuns.length === 0) return;
    setSelectedRunId((prev) => {
      if (prev && combinedRuns.some((item) => item.run_id === prev)) return prev;
      return combinedRuns[0].run_id;
    });
  }, [combinedRuns]);

  const refreshSelectedRun = useCallback(
    async (runId: string | null) => {
      if (!runId || sandboxRecords[runId]) {
        setSharedRunDetail(null);
        return;
      }
      const detail = await getRun(runId);
      setSharedRunDetail(detail);
    },
    [sandboxRecords],
  );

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

  const handleSandboxRunCreated = (record: RunRecord) => {
    setSandboxRecords((prev) => ({ ...prev, [record.run_id]: record }));
    const summary = summarizeRecord(record);
    setSandboxSummaries((prev) => [
      summary,
      ...prev.filter((item) => item.run_id !== record.run_id),
    ]);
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
    (targetTab: TabId = "runs", preselectMode?: ShutdownModeName) => {
      if (preselectMode) {
        setFlags((prev) => ({
          ...prev,
          shutdown_mode: preselectMode,
          revision: prev.revision + 1,
          updated_at: new Date().toISOString(),
        }));
        if (devHealth?.ok) {
          void updateManualFlags({ shutdown_mode: preselectMode }).then((res) => {
            if (res.ok) {
              setFlags((prev) => ({ ...prev, ...res.data }));
            }
          });
        }
      }

      runViewTransition(() => {
        setActiveTab(targetTab);
        setInEngine(true);
      }, "#main-content");
    },
    [devHealth, runViewTransition],
  );

  const handleOpenWelcome = useCallback(() => {
    runViewTransition(() => {
      setInEngine(false);
    }, "#welcome-hero");
  }, [runViewTransition]);

  const handleQuickSingle = async () => {
    if (!devHealth?.ok) {
      setActiveTab("switches");
      setGlobalNotice({
        tone: "warn",
        text: "Sandbox bridge (:8001) is offline. Start it via `make -C simple_web_testing simpleUI`.",
      });
      return;
    }
    setQuickBusy("single");
    setGlobalNotice(null);
    const res = await triggerSandboxRun(108);
    setQuickBusy(null);
    if (res.ok) {
      setFlags(res.data.flags);
      handleSandboxRunCreated(res.data.record);
      setSelectedRunId(res.data.record.run_id);
      setGlobalNotice({
        tone: res.data.summary.requests_failed === 0 ? "ok" : "fail",
        text: `Completed ${res.data.record.run_id} (${formatModeName(res.data.summary.assigned_mode)}): ${res.data.summary.requests_completed}/${res.data.summary.requests_total} saved, ${res.data.summary.requests_failed} dropped.`,
      });
    } else if (res.status === 409) {
      setActiveTab("switches");
      setGlobalNotice({
        tone: "warn",
        text: `Blocked by kill switch (HTTP 409): ${res.error}`,
      });
    } else {
      setGlobalNotice({
        tone: "fail",
        text: `Rehearsal failed: ${res.error}`,
      });
    }
  };

  const handleQuickCompare = async () => {
    if (!devHealth?.ok) {
      setActiveTab("switches");
      setGlobalNotice({
        tone: "warn",
        text: "Sandbox bridge (:8001) is offline. Start it via `make -C simple_web_testing simpleUI`.",
      });
      return;
    }
    setQuickBusy("compare");
    setGlobalNotice(null);
    const res = await triggerCompareAll(108);
    setQuickBusy(null);
    if (res.ok) {
      setFlags(res.data.flags);
      res.data.comparisons.forEach((row) => handleSandboxRunCreated(row.record));
      const latest = res.data.comparisons[res.data.comparisons.length - 1]?.record;
      if (latest) setSelectedRunId(latest.run_id);
      setGlobalNotice({
        tone: "ok",
        text: `4-mode comparison finished (${formatProfileName(res.data.flags.profile)}) — added 4 sandbox runs to the log.`,
      });
    } else if (res.status === 409) {
      setActiveTab("switches");
      setGlobalNotice({
        tone: "warn",
        text: `Blocked by kill switch (HTTP 409): ${res.error}`,
      });
    } else {
      setGlobalNotice({
        tone: "fail",
        text: `Comparison failed: ${res.error}`,
      });
    }
  };

  const resolvedRunDetail: Fetched<RunRecord> | null = useMemo(() => {
    if (!selectedRunId) return null;
    const localRecord = sandboxRecords[selectedRunId];
    if (localRecord) {
      return { ok: true, data: localRecord, status: 200, latencyMs: 0 };
    }
    return sharedRunDetail;
  }, [selectedRunId, sandboxRecords, sharedRunDetail]);

  const envCount = results?.ok ? results.data.environments.length : 0;
  const anySynthetic =
    combinedRuns.some((r) => r.synthetic) || (results?.ok ? results.data.synthetic : false);

  const navItems: NavItemDef[] = [
    { id: "runs", label: "Rollout Runs", count: String(combinedRuns.length) },
    { id: "switches", label: "Feature Switches", count: flags.rehearsals_enabled ? "ON" : "OFF" },
    { id: "detail", label: "Run Lifecycle" },
    { id: "results", label: "Strategy Benchmarks", count: envCount > 0 ? String(envCount) : undefined },
    { id: "guide", label: "System & API" },
  ];

  const panelHiddenAttr = (id: TabId) =>
    activeTab === id ? undefined : ("until-found" as unknown as boolean);

  if (!inEngine) {
    return (
      <WelcomePage
        runs={combinedRuns}
        results={results}
        health={health}
        devHealth={devHealth}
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
        devHealth={devHealth}
        flags={flags}
      />

      <div className="ot-workspace">
        <TopBar
          health={health}
          devHealth={devHealth}
          flags={flags}
          autoPoll={autoPoll}
          onTogglePoll={() => setAutoPoll((v) => !v)}
          onRefresh={handleManualRefresh}
          onNavigate={setActiveTab}
          lastUpdated={lastUpdated}
          anySynthetic={anySynthetic}
        />

        <main id="main-content" tabIndex={-1} className="ot-main">
          {globalNotice && (
            <div
              role="status"
              aria-live="polite"
              className={`ot-banner tone-${globalNotice.tone}`}
              style={{ marginBlockEnd: "20px" }}
            >
              <span>{globalNotice.text}</span>
              <button
                type="button"
                className="ot-btn ot-btn-sm"
                onClick={() => setGlobalNotice(null)}
              >
                Dismiss
              </button>
            </div>
          )}

          <div
            ref={(el) => {
              panelRefs.current.runs = el;
            }}
            role="tabpanel"
            aria-labelledby="tab-runs"
            hidden={panelHiddenAttr("runs")}
          >
            <RunsListPanel
              runs={combinedRuns}
              selectedRunId={selectedRunId}
              flags={flags}
              quickBusy={quickBusy}
              onInspectRun={handleInspectRun}
              onOpenSwitches={() => setActiveTab("switches")}
              onOpenResults={() => setActiveTab("results")}
              onTriggerSingle={() => void handleQuickSingle()}
              onTriggerCompare={() => void handleQuickCompare()}
            />
          </div>

          <div
            ref={(el) => {
              panelRefs.current.switches = el;
            }}
            role="tabpanel"
            aria-labelledby="tab-switches"
            hidden={panelHiddenAttr("switches")}
          >
            <FeatureControlPanel
              devHealth={devHealth}
              flags={flags}
              onFlagsChanged={setFlags}
              onSandboxRunCreated={handleSandboxRunCreated}
              onKindRunPublished={handleManualRefresh}
              onInspectRun={handleInspectRun}
              onBackToRuns={() => setActiveTab("runs")}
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
              runs={combinedRuns}
              selectedRunId={selectedRunId}
              onSelectRun={setSelectedRunId}
              runDetail={resolvedRunDetail}
              onBackToList={() => setActiveTab("runs")}
              onOpenSwitches={() => setActiveTab("switches")}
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
              runs={combinedRuns}
              results={results}
              devHealth={devHealth}
              onBackToRuns={() => setActiveTab("runs")}
              onInspectRun={handleInspectRun}
              onSandboxRunCreated={handleSandboxRunCreated}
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
              devHealth={devHealth}
              runs={runs}
              results={results}
              onBackToRuns={() => setActiveTab("runs")}
            />
          </div>
        </main>

        <footer className="ot-footer">
          <span>Dr Doom — Simple Web Testing UI (Development Use Only · No Flagsmith Keys)</span>
          <span>/api &rarr; :8000 · /dev-api &rarr; :8001</span>
        </footer>
      </div>
    </div>
  );
}
