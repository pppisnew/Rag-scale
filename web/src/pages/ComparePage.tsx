import { useEffect, useMemo, useState } from "react";
import { ArrowLeftRight, Loader2 } from "lucide-react";
import { apiGet } from "../lib/api";
import type { DiffResult, RunEntry } from "../lib/types";
import { buildRunOptions } from "../components/Badges";
import { Button } from "../components/ui/Button";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { Select } from "../components/ui/Select";

interface ComparePageProps {
  runs: RunEntry[];
  initialA?: string;
  initialB?: string;
  initialBudget?: number;
  onInspectQuery: (runId: string, qid: string, budget: number) => void;
}

const BUDGET_OPTIONS = [
  { value: 256, label: "256" },
  { value: 512, label: "512" },
  { value: 1024, label: "1024" },
];

export function ComparePage({
  runs,
  initialA,
  initialB,
  initialBudget,
  onInspectQuery,
}: ComparePageProps) {
  const completedRuns = useMemo(() => runs.filter((r) => r.status === "completed"), [runs]);
  const defaultA =
    initialA ||
    completedRuns.find((r) => r.is_baseline)?.run_id ||
    completedRuns[1]?.run_id ||
    completedRuns[0]?.run_id ||
    "";
  const defaultB = initialB || completedRuns[0]?.run_id || defaultA;

  const [runA, setRunA] = useState(defaultA);
  const [runB, setRunB] = useState(defaultB);
  const [budget, setBudget] = useState(initialBudget || 512);
  const [diff, setDiff] = useState<DiffResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (completedRuns.length === 0) return;
    setRunA((prev) =>
      prev && completedRuns.some((r) => r.run_id === prev) ? prev : defaultA
    );
    setRunB((prev) =>
      prev && completedRuns.some((r) => r.run_id === prev) ? prev : defaultB
    );
  }, [completedRuns, defaultA, defaultB]);

  useEffect(() => {
    if (initialA) setRunA(initialA);
    if (initialB) setRunB(initialB);
    if (initialBudget) setBudget(initialBudget);
  }, [initialA, initialB, initialBudget]);

  useEffect(() => {
    if (!runA || !runB) return;
    setLoading(true);
    setError(null);
    apiGet<DiffResult>(
      `/api/v1/diff?a=${encodeURIComponent(runA)}&b=${encodeURIComponent(runB)}&budget=${budget}`
    )
      .then(setDiff)
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, [runA, runB, budget]);

  const runOptions = useMemo(() => buildRunOptions(completedRuns), [completedRuns]);
  const totalWtl = diff ? diff.win_tie_loss.wins + diff.win_tie_loss.ties + diff.win_tie_loss.losses : 0;

  return (
    <div className="space-y-5">
      <div className="panel p-4 flex flex-wrap items-end gap-3">
        <div>
          <label className="block text-[11px] font-medium text-[var(--text-muted)] mb-1">Baseline (A)</label>
          <Select
            value={runA}
            onChange={setRunA}
            options={runOptions}
            size="md"
            className="w-[235px]"
            menuClassName="w-[330px]"
            emptyText="暂无已完成快照"
            placeholder="选择 Baseline 快照"
            ariaLabel="选择 Baseline (A) 快照"
            renderValue={(opt) => (
              <span className="font-mono text-[13px] tabular-nums truncate">{opt.label}</span>
            )}
          />
        </div>

        <Button
          variant="secondary"
          size="icon-sm"
          title="交换 A / B"
          aria-label="交换 A / B"
          disabled={!runA || !runB || runA === runB}
          onClick={() => {
            setRunA(runB);
            setRunB(runA);
          }}
          className="mb-0.5"
        >
          <ArrowLeftRight className="w-4 h-4" />
        </Button>

        <div>
          <label className="block text-[11px] font-medium text-[var(--text-muted)] mb-1">Candidate (B)</label>
          <Select
            value={runB}
            onChange={setRunB}
            options={runOptions}
            size="md"
            className="w-[235px]"
            menuClassName="w-[330px]"
            emptyText="暂无已完成快照"
            placeholder="选择 Candidate 快照"
            ariaLabel="选择 Candidate (B) 快照"
            renderValue={(opt) => (
              <span className="font-mono text-[13px] tabular-nums truncate">{opt.label}</span>
            )}
          />
        </div>

        <div>
          <label className="block text-[11px] font-medium text-[var(--text-muted)] mb-1">对比分块 (tokens)</label>
          <SegmentedControl
            value={budget}
            onChange={setBudget}
            options={BUDGET_OPTIONS}
            size="md"
            ariaLabel="选择对比分块档位"
          />
        </div>

        {loading && (
          <div className="h-9 flex items-center">
            <Loader2 className="w-4 h-4 animate-spin text-blue-500" />
          </div>
        )}
      </div>

      {error && (
        <div className="panel p-4 text-sm text-rose-600">{error}</div>
      )}

      {diff && (
        <>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3.5">
            {diff.strategy_deltas.map((d) => {
              const delta = d.ndcg_delta;
              const color =
                delta === null
                  ? "text-[var(--text-muted)]"
                  : delta > 0.005
                  ? "text-emerald-600 dark:text-emerald-400"
                  : delta < -0.005
                  ? "text-rose-600 dark:text-rose-400"
                  : "text-[var(--text-primary)]";
              return (
                <div key={d.strategy} className="panel p-4">
                  <div className="text-xs text-[var(--text-muted)]">{d.strategy} · ΔnDCG@10</div>
                  <div className={`mt-1 text-2xl font-bold tabular-nums ${color}`}>
                    {delta === null ? "N/A" : `${delta >= 0 ? "+" : ""}${delta.toFixed(6)}`}
                  </div>
                  <div className="mt-1 text-xs text-[var(--text-muted)] tabular-nums">
                    A: {d.ndcg_a?.toFixed(4) ?? "N/A"} → B: {d.ndcg_b?.toFixed(4) ?? "N/A"}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="panel p-4 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold">
                逐条 Query 胜 / 平 / 负（主策略 <code className="inline-code">{diff.primary_strategy}</code>）
              </span>
              <span className="tabular-nums text-[var(--text-muted)]">
                胜 {diff.win_tie_loss.wins} · 平 {diff.win_tie_loss.ties} · 负 {diff.win_tie_loss.losses}
              </span>
            </div>
            {totalWtl > 0 && (
              <div className="h-3 rounded-full overflow-hidden flex bg-[var(--surface-subtle)]">
                <div className="bg-emerald-500" style={{ width: `${(diff.win_tie_loss.wins / totalWtl) * 100}%` }} />
                <div className="bg-slate-400" style={{ width: `${(diff.win_tie_loss.ties / totalWtl) * 100}%` }} />
                <div className="bg-rose-500" style={{ width: `${(diff.win_tie_loss.losses / totalWtl) * 100}%` }} />
              </div>
            )}
            <p className="text-xs text-[var(--text-muted)]">{diff.summary_markdown}</p>
          </div>

          <div className="panel p-4">
            <h2 className="text-sm font-semibold mb-3">逐条 Query 变化明细（按 ΔnDCG 升序，点击行下钻 Candidate 快照）</h2>
            <div className="overflow-x-auto max-h-[420px]">
              <table className="w-full text-xs text-left">
                <thead className="sticky top-0 bg-[var(--surface-card)] border-b border-[var(--border-color)] text-[var(--text-muted)] whitespace-nowrap">
                  <tr>
                    <th className="py-2 pr-3">qid</th>
                    <th className="py-2 px-2">风格 / 类别</th>
                    <th className="py-2 px-2">Query</th>
                    <th className="py-2 px-2 text-right">A</th>
                    <th className="py-2 px-2 text-right">B</th>
                    <th className="py-2 pl-2 text-right">ΔnDCG@10</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-color)] tabular-nums">
                  {diff.all_query_diffs.map((q) => (
                    <tr
                      key={q.qid}
                      onClick={() => onInspectQuery(runB, q.qid, budget)}
                      className="hover:bg-[var(--surface-subtle)] cursor-pointer transition-colors"
                    >
                      <td className="py-2 pr-3 font-medium">{q.qid}</td>
                      <td className="py-2 px-2 text-[var(--text-muted)]">{q.style} · {q.category}</td>
                      <td className="py-2 px-2 max-w-[420px] truncate">{q.query}</td>
                      <td className="py-2 px-2 text-right">{q.ndcg_a.toFixed(4)}</td>
                      <td className="py-2 px-2 text-right">{q.ndcg_b.toFixed(4)}</td>
                      <td
                        className={`py-2 pl-2 text-right font-semibold ${
                          q.delta > 0
                            ? "text-emerald-600 dark:text-emerald-400"
                            : q.delta < 0
                            ? "text-rose-600 dark:text-rose-400"
                            : ""
                        }`}
                      >
                        {q.delta >= 0 ? "+" : ""}{q.delta.toFixed(4)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
