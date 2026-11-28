import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  getDevHealth,
  getHealth,
  getManualFlags,
  getResults,
  getRun,
  getRuns,
  getSandboxRuns,
  type DevHealth,
  type Fetched,
  type HealthStatus,
  type ManualFlagState,
  type Results,
  type RunList,
  type RunRecord,
  type RunSummary,
} from "./api";
import FeatureControlPanel from "./components/FeatureControlPanel";
import ResultsPanel from "./components/ResultsPanel";
import RunsPanel, { type CombinedRunItem } from "./components/RunsPanel";
import SystemGuidePanel from "./components/SystemGuidePanel";
import TopBar, { type TabDef, type TabId } from "./components/TopBar";

const POLL_INTERVAL_MS = 4000;

const DEFAULT_FLAGS: ManualFlagState = {
  rehearsals_enabled: true,
  shutdown_mode: "sleep_then_drain",
  prestop_sleep_seconds: 12,
  drain_timeout_seconds: 25,
  profile: "long_requests",
  revision: 1,
  updated_at: new Date().toISOString(),
};

const TAB_TITLES: Record<TabId, string> = {
  switches: "Feature Switches | Simple Testing UI | Dr Doom",
  runs: "Runs & Timeline | Simple Testing UI | Dr Doom",
  results: "Experiment Results | Simple Testing UI | Dr Doom",
  guide: "How It Works & API | Simple Testing UI | Dr Doom",
};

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
  const [activeTab, setActiveTab] = useState<TabId>("switches");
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

  const panelRefs = useRef<Record<TabId, HTMLDivElement | null>>({
    switches: null,
    runs: null,
    results: null,
    guide: null,
  });

  useEffect(() => {
    document.title = TAB_TITLES[activeTab];
  }, [activeTab]);

  useEffect(() => {
    const cleanups: (() => void)[] = [];
    (["switches", "runs", "results", "guide"] as TabId[]).forEach((tabId) => {
      const node = panelRefs.current[tabId];
      if (!node) return;
      const handler = () => setActiveTab(tabId);
      node.addEventListener("beforematch", handler);
      cleanups.push(() => node.removeEventListener("beforematch", handler));
    });
    return () => cleanups.forEach((fn) => fn());
  }, []);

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
      setFlags(flagRes.data);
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
    setActiveTab("runs");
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

  const tabs: TabDef[] = [
    { id: "switches", label: "1. Feature Switches" },
    { id: "runs", label: "2. Runs & Timeline", count: String(combinedRuns.length) },
    { id: "results", label: "3. Experiment Results", count: String(envCount) },
    { id: "guide", label: "4. How It Works & API" },
  ];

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
        devHealth={devHealth}
        autoPoll={autoPoll}
        onTogglePoll={() => setAutoPoll((v) => !v)}
        onRefresh={handleManualRefresh}
        lastUpdated={lastUpdated}
        anySynthetic={anySynthetic}
      />

      <main id="main-content" tabIndex={-1} className="nb-panels-grid">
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
            onInspectRun={handleInspectRun}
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
            runs={combinedRuns}
            selectedRunId={selectedRunId}
            onSelectRun={setSelectedRunId}
            runDetail={resolvedRunDetail}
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
          <SystemGuidePanel
            health={health}
            devHealth={devHealth}
            runs={runs}
            results={results}
          />
        </div>
      </main>

      <footer className="nb-footer">
        <span>
          Dr Doom — Simple Web Testing UI (Development Use Only · No Flagsmith Keys in Browser)
        </span>
        <span>Proxies: /api &rarr; :8000 · /dev-api &rarr; :8001</span>
      </footer>
    </div>
  );
}
