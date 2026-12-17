import { useEffect, useState } from "react";
import { Check, OctagonX, Terminal } from "lucide-react";
import { apiPost } from "../lib/api";
import type { RunEntry } from "../lib/types";
import { StatusBadge } from "../components/Badges";

interface RunsPageProps {
  runs: RunEntry[];
  readonly: boolean;
  watchedRunId: string;
  onSelectRun: (runId: string) => void;
  onWatchRun: (runId: string) => void;
  onRefreshRuns: () => void;
}

interface TraceEvent {
  ts: string;
  event: string;
  details: Record<string, unknown>;
}

export function RunsPage({
  runs,
  readonly,
  watchedRunId,
  onSelectRun,
  onWatchRun,
  onRefreshRuns,
}: RunsPageProps) {
  const [liveState, setLiveState] = useState<Record<string, unknown> | null>(null);
  const [logs, setLogs] = useState<TraceEvent[]>([]);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!watchedRunId) return;
    setLogs([]);
    setLiveState(null);
    const es = new EventSource(`/api/v1/runs/${encodeURIComponent(watchedRunId)}/events`);
    es.addEventListener("state", (ev) => {
      setLiveState(JSON.parse((ev as MessageEvent).data));
    });
    es.addEventListener("trace", (ev) => {
      const item = JSON.parse((ev as MessageEvent).data) as TraceEvent;
      setLogs((prev) => [...prev.slice(-200), item]);
    });
    es.addEventListener("done", () => {
      es.close();
      onRefreshRuns();
    });
    es.onerror = () => es.close();
    return () => es.close();
  }, [watchedRunId, onRefreshRuns]);

  async function handleCancel(rid: string) {
    try {
      await apiPost(`/api/v1/runs/${encodeURIComponent(rid)}/cancel`);
      setActionMsg(`已中止运行 ${rid}`);
      onRefreshRuns();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "中止失败");
    }
  }

  async function handlePublish(rid: string) {
    try {
      await apiPost(`/api/v1/runs/${encodeURIComponent(rid)}/publish`);
      setActionMsg(`已将 ${rid} 设为当前基线并同步至顶层 out/ 与 docs/report.md`);
      onRefreshRuns();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "发布失败");
    }
  }

  const progressPct = Math.round(Number(liveState?.progress ?? 0) * 100);

  return (
    <div className="space-y-5">
      {actionMsg && (
        <div className="panel p-3 text-xs bg-blue-500/10 border-blue-500/30">{actionMsg}</div>
      )}

      {watchedRunId && (
        <div className="panel p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Terminal className="w-4 h-4 text-blue-500" />
              <span className="text-sm font-semibold">实时日志与阶段进度：{watchedRunId}</span>
              {liveState?.status ? <StatusBadge status={String(liveState.status)} /> : null}
            </div>
            <div className="flex items-center gap-3 text-xs tabular-nums">
              <span>阶段：{String(liveState?.stage || "-")}</span>
              <span>进度：{progressPct}%</span>
              {!readonly && (liveState?.status === "running" || liveState?.status === "pending") && (
                <button
                  type="button"
                  onClick={() => handleCancel(watchedRunId)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-rose-600 text-white hover:bg-rose-700"
                >
                  <OctagonX className="w-3.5 h-3.5" />
                  中止运行
                </button>
              )}
            </div>
          </div>

          <div className="h-2 rounded-full bg-[var(--surface-subtle)] overflow-hidden">
            <div className="h-full bg-blue-600 transition-all duration-300" style={{ width: `${progressPct}%` }} />
          </div>

          <div className="rounded-lg bg-slate-950 text-slate-200 font-mono text-xs p-3 max-h-60 overflow-y-auto space-y-1">
            {logs.length === 0 ? (
              <div className="text-slate-400">暂无 trace.jsonl 日志记录（历史同步运行或等待事件到达）</div>
            ) : (
              logs.map((l, idx) => (
                <div key={idx}>
                  <span className="text-slate-500">[{l.ts}]</span>{" "}
                  <span className="text-emerald-400">{l.event}</span>{" "}
                  <span className="text-slate-300">{JSON.stringify(l.details)}</span>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      <div className="panel p-4">
        <h2 className="text-sm font-semibold mb-3">实验快照列表（`out/runs/`）</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead>
              <tr className="border-b border-[var(--border-color)] text-[var(--text-muted)]">
                <th className="py-2 pr-3">Run ID</th>
                <th className="py-2 px-2">状态</th>
                <th className="py-2 px-2">exp</th>
                <th className="py-2 px-2">模式</th>
                <th className="py-2 px-2">配置指纹</th>
                <th className="py-2 px-2">创建时间</th>
                <th className="py-2 pl-2 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-color)] tabular-nums">
              {runs.map((r) => (
                <tr key={r.run_id} className="hover:bg-[var(--surface-subtle)]">
                  <td className="py-2 pr-3 font-medium">
                    {r.run_id}{" "}
                    {r.is_baseline && (
                      <span className="ml-1 text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-600 dark:text-indigo-300">
                        基线
                      </span>
                    )}
                  </td>
                  <td className="py-2 px-2"><StatusBadge status={r.status} /></td>
                  <td className="py-2 px-2">{r.exp || "all"}</td>
                  <td className="py-2 px-2">{r.offline_mode ? "离线占位" : "实网"}</td>
                  <td className="py-2 px-2 font-mono">{r.config_sha256_8 || "-"}</td>
                  <td className="py-2 px-2 text-[var(--text-muted)]">{r.created_at || "-"}</td>
                  <td className="py-2 pl-2 text-right space-x-1.5">
                    <button
                      type="button"
                      onClick={() => onSelectRun(r.run_id)}
                      className="px-2 py-1 rounded border border-[var(--border-color)] hover:bg-[var(--surface-bg)]"
                    >
                      查看指标
                    </button>
                    <button
                      type="button"
                      onClick={() => onWatchRun(r.run_id)}
                      className="px-2 py-1 rounded border border-[var(--border-color)] hover:bg-[var(--surface-bg)]"
                    >
                      查看日志
                    </button>
                    {!readonly && r.status === "completed" && !r.is_baseline && (
                      <button
                        type="button"
                        onClick={() => handlePublish(r.run_id)}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded bg-emerald-600 text-white hover:bg-emerald-700"
                      >
                        <Check className="w-3 h-3" />
                        设为基线
                      </button>
                    )}
                    {!readonly && (r.status === "running" || r.status === "pending") && (
                      <button
                        type="button"
                        onClick={() => handleCancel(r.run_id)}
                        className="px-2 py-1 rounded bg-rose-600 text-white hover:bg-rose-700"
                      >
                        中止
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
