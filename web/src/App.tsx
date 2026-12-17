import { useCallback, useEffect, useState } from "react";
import { apiGet, buildHash, parseHashRoute } from "./lib/api";
import type {
  E2Row,
  HealthInfo,
  MetricRow,
  RouteTab,
  RunEntry,
  RunSummary,
  SliceRow,
  StatRow,
} from "./lib/types";
import { Layout } from "./components/Layout";
import { NewRunDrawer } from "./components/NewRunDrawer";
import { OverviewPage } from "./pages/OverviewPage";
import { AnalysisPage } from "./pages/AnalysisPage";
import { ComparePage } from "./pages/ComparePage";
import { BadCasesPage } from "./pages/BadCasesPage";
import { RunsPage } from "./pages/RunsPage";
import { DocsPage } from "./pages/DocsPage";

export function App() {
  const [route, setRoute] = useState(parseHashRoute);
  const [dark, setDark] = useState(false);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [runs, setRuns] = useState<RunEntry[]>([]);
  const [selectedRunId, setSelectedRunId] = useState("");
  const [watchedRunId, setWatchedRunId] = useState("");
  const [summary, setSummary] = useState<RunSummary | null>(null);
  const [metricsE1, setMetricsE1] = useState<MetricRow[]>([]);
  const [metricsE2, setMetricsE2] = useState<E2Row[]>([]);
  const [metricsE5, setMetricsE5] = useState<MetricRow[]>([]);
  const [statsE1, setStatsE1] = useState<StatRow[]>([]);
  const [statsE5, setStatsE5] = useState<StatRow[]>([]);
  const [slices, setSlices] = useState<SliceRow[]>([]);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drillCtx, setDrillCtx] = useState<{ qid?: string; budget?: number; strategy?: string }>({});
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);

  useEffect(() => {
    const onHash = () => setRoute(parseHashRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const refreshRuns = useCallback(async () => {
    const [h, r] = await Promise.all([
      apiGet<HealthInfo>("/api/v1/health"),
      apiGet<{ runs: RunEntry[]; baseline_run_id: string | null }>("/api/v1/runs"),
    ]);
    setHealth(h);
    setRuns(r.runs);
    setSelectedRunId((prev) => {
      if (route.runId && r.runs.some((x) => x.run_id === route.runId)) return route.runId;
      if (prev && r.runs.some((x) => x.run_id === prev)) return prev;
      return r.baseline_run_id || r.runs[0]?.run_id || "";
    });
    setWatchedRunId((prev) => prev || r.runs[0]?.run_id || "");
  }, [route.runId]);

  useEffect(() => {
    refreshRuns().catch((e: Error) => setErr(e.message));
  }, [refreshRuns]);

  useEffect(() => {
    if (!selectedRunId) return;
    const enc = encodeURIComponent(selectedRunId);
    Promise.all([
      apiGet<RunSummary>(`/api/v1/runs/${enc}/summary`),
      apiGet<{ e1: MetricRow[]; e2: E2Row[]; e5: MetricRow[] }>(`/api/v1/runs/${enc}/metrics`),
      apiGet<{ e1: StatRow[]; e5: StatRow[] }>(`/api/v1/runs/${enc}/stats`),
      apiGet<{ slices: SliceRow[] }>(`/api/v1/runs/${enc}/slices`),
    ])
      .then(([sum, m, st, sl]) => {
        setSummary(sum);
        setMetricsE1(m.e1);
        setMetricsE2(m.e2);
        setMetricsE5(m.e5);
        setStatsE1(st.e1);
        setStatsE5(st.e5);
        setSlices(sl.slices);
        setErr(null);
      })
      .catch((e: Error) => setErr(e.message));
  }, [selectedRunId]);

  function navigateTab(tab: RouteTab) {
    window.location.hash = buildHash({ tab, runId: selectedRunId });
  }

  return (
    <Layout
      tab={route.tab}
      onTabChange={navigateTab}
      runs={runs}
      selectedRunId={selectedRunId}
      onSelectRun={(rid) => {
        setSelectedRunId(rid);
        window.location.hash = buildHash({ tab: route.tab, runId: rid });
      }}
      health={health}
      dark={dark}
      onToggleDark={() => setDark((d) => !d)}
      onOpenNewRun={() => setDrawerOpen(true)}
      offlineMode={Boolean(summary?.manifest?.offline_mode)}
    >
      {err && <div className="panel p-4 text-sm text-rose-600">{err}</div>}

      {route.tab === "overview" && summary && (
        <OverviewPage
          summary={summary}
          metricsE1={metricsE1}
          metricsE2={metricsE2}
          statsE1={statsE1}
          statsE5={statsE5}
          slices={slices}
          dark={dark}
          onDrillToBadCases={(budget, strategy) => {
            setDrillCtx({ budget, strategy });
            window.location.hash = buildHash({ tab: "badcases", runId: selectedRunId, budget });
          }}
        />
      )}

      {route.tab === "analysis" && (
        <AnalysisPage
          statsE1={statsE1}
          statsE5={statsE5}
          metricsE2={metricsE2}
          metricsE5={metricsE5}
          slices={slices}
          dark={dark}
        />
      )}

      {route.tab === "compare" && (
        <ComparePage
          runs={runs}
          initialA={route.a}
          initialB={route.b}
          initialBudget={route.budget}
          onInspectQuery={(rid, qid, budget) => {
            setSelectedRunId(rid);
            setDrillCtx({ qid, budget });
            window.location.hash = buildHash({ tab: "badcases", runId: rid, qid, budget });
          }}
        />
      )}

      {route.tab === "badcases" && selectedRunId && (
        <BadCasesPage
          runId={selectedRunId}
          initialQid={route.qid || drillCtx.qid}
          initialBudget={route.budget || drillCtx.budget}
          initialStrategy={drillCtx.strategy}
        />
      )}

      {route.tab === "runs" && (
        <RunsPage
          runs={runs}
          readonly={Boolean(health?.readonly)}
          watchedRunId={watchedRunId || selectedRunId}
          onSelectRun={(rid) => {
            setSelectedRunId(rid);
            window.location.hash = buildHash({ tab: "overview", runId: rid });
          }}
          onWatchRun={(rid) => setWatchedRunId(rid)}
          onRefreshRuns={refreshRuns}
        />
      )}

      {route.tab === "docs" && (
        <DocsPage
          readonly={Boolean(health?.readonly)}
          initialSection={route.docSection}
          onSectionChange={(sec) => {
            window.location.hash = buildHash({
              tab: "docs",
              runId: selectedRunId,
              docSection: sec,
            });
          }}
          onNavigate={navigateTab}
          onOpenNewRun={() => setDrawerOpen(true)}
        />
      )}

      <NewRunDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        onStarted={(started) => {
          setDrawerOpen(false);
          setWatchedRunId(started.run_id);
          refreshRuns();
          window.location.hash = buildHash({ tab: "runs", runId: started.run_id });
        }}
      />
    </Layout>
  );
}
