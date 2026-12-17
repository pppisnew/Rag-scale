import { useEffect, useState } from "react";
import { Loader2, Play, ShieldAlert, X } from "lucide-react";
import { apiGet, apiPost } from "../lib/api";
import type { ConfigItem, RunEntry, RunEstimate } from "../lib/types";

interface NewRunDrawerProps {
  open: boolean;
  onClose: () => void;
  onStarted: (run: RunEntry) => void;
}

const ALL_BUDGETS = [256, 512, 1024];

export function NewRunDrawer({ open, onClose, onStarted }: NewRunDrawerProps) {
  const [configs, setConfigs] = useState<ConfigItem[]>([]);
  const [configPath, setConfigPath] = useState("configs/default.json");
  const [exp, setExp] = useState("all");
  const [budgets, setBudgets] = useState<number[]>([256, 512, 1024]);
  const [rerankPool, setRerankPool] = useState(20);
  const [freshLatency, setFreshLatency] = useState(false);
  const [estimate, setEstimate] = useState<RunEstimate | null>(null);
  const [estimating, setEstimating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    apiGet<{ configs: ConfigItem[] }>("/api/v1/configs")
      .then((res) => setConfigs(res.configs))
      .catch(() => {});
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setEstimating(true);
    setError(null);
    apiPost<RunEstimate>("/api/v1/runs/estimate", {
      config_path: configPath,
      exp,
      budgets,
      rerank_pool: rerankPool,
      fresh_latency: freshLatency,
    })
      .then((res) => {
        if (!cancelled) setEstimate(res);
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setEstimating(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, configPath, exp, budgets, rerankPool, freshLatency]);

  if (!open) return null;

  function toggleBudget(b: number) {
    setBudgets((prev) => {
      if (prev.includes(b)) {
        return prev.length > 1 ? prev.filter((x) => x !== b) : prev;
      }
      return [...prev, b].sort((a, c) => a - c);
    });
  }

  async function handleStart() {
    setSubmitting(true);
    setError(null);
    try {
      const started = await apiPost<RunEntry>("/api/v1/runs", {
        config_path: configPath,
        exp,
        budgets,
        rerank_pool: rerankPool,
        fresh_latency: freshLatency,
      });
      onStarted(started);
    } catch (err) {
      setError(err instanceof Error ? err.message : "启动失败");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[1px]">
      <div className="w-full max-w-md bg-[var(--surface-card)] h-full border-l border-[var(--border-color)] flex flex-col shadow-2xl">
        <div className="h-14 px-5 border-b border-[var(--border-color)] flex items-center justify-between">
          <h2 className="text-base font-semibold">发起新实验（独立快照）</h2>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-[var(--surface-subtle)] text-[var(--text-muted)]"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-xs text-blue-800 dark:text-blue-200 flex gap-2">
            <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
            <span>默认仅写入独立 `out/runs/&lt;run_id&gt;/`，绝不覆盖当前冻结的 `v1.0` 基线报告；需手动点击「设为当前基线」才发布。</span>
          </div>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">基础配置文件</label>
            <select
              value={configPath}
              onChange={(e) => {
                setConfigPath(e.target.value);
                const found = configs.find((c) => c.path === e.target.value);
                if (found?.budgets?.length) setBudgets(found.budgets);
                if (found?.rerank_pool) setRerankPool(found.rerank_pool);
              }}
              className="w-full rounded-lg border border-[var(--border-color)] bg-[var(--surface-bg)] px-3 py-2 text-sm"
            >
              {(configs.length ? configs : [{ name: "default.json", path: "configs/default.json" }]).map((c) => (
                <option key={c.path} value={c.path}>
                  {c.path}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">实验范围 (`--exp`)</label>
            <div className="grid grid-cols-5 gap-1.5">
              {["all", "e1", "e2", "e4", "e5"].map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setExp(item)}
                  className={`py-1.5 rounded-lg text-xs font-medium border ${
                    exp === item
                      ? "bg-blue-600 text-white border-blue-600"
                      : "border-[var(--border-color)] hover:bg-[var(--surface-subtle)]"
                  }`}
                >
                  {item.toUpperCase()}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">分块档位覆写</label>
            <div className="flex gap-2">
              {ALL_BUDGETS.map((b) => {
                const active = budgets.includes(b);
                return (
                  <button
                    key={b}
                    type="button"
                    onClick={() => toggleBudget(b)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium border tabular-nums ${
                      active
                        ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900 border-transparent"
                        : "border-[var(--border-color)] text-[var(--text-muted)]"
                    }`}
                  >
                    {b} tokens
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            <div className="flex justify-between text-xs mb-1.5">
              <span className="font-medium text-[var(--text-muted)]">S3 重排池 (`rerank_pool`)</span>
              <span className="font-semibold tabular-nums">{rerankPool}</span>
            </div>
            <input
              type="range"
              min={5}
              max={100}
              step={5}
              value={rerankPool}
              onChange={(e) => setRerankPool(Number(e.target.value))}
              className="w-full accent-blue-600"
            />
          </div>

          <label className="flex items-center justify-between p-3 rounded-lg border border-[var(--border-color)] cursor-pointer">
            <div>
              <div className="text-sm font-medium">强制重测真实 API 延迟 (`--fresh-latency`)</div>
              <div className="text-xs text-[var(--text-muted)]">关闭延迟缓存复用，重新串行采样 e2e_ms</div>
            </div>
            <input
              type="checkbox"
              checked={freshLatency}
              onChange={(e) => setFreshLatency(e.target.checked)}
              className="h-4 w-4 accent-blue-600"
            />
          </label>

          <div className="rounded-xl border border-[var(--border-color)] bg-[var(--surface-bg)] p-3.5 space-y-2">
            <div className="flex items-center justify-between text-xs font-semibold text-[var(--text-muted)]">
              <span>运行前资源与费用预估</span>
              {estimating && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            </div>
            {estimate && (
              <div className="grid grid-cols-2 gap-2 text-xs tabular-nums">
                <div>
                  向量缓存命中：
                  <strong>
                    {estimate.embed_cached}/{estimate.embed_total} ({(estimate.cache_hit_rate * 100).toFixed(1)}%)
                  </strong>
                </div>
                <div>
                  预计重排调用：<strong>{estimate.rerank_requests_estimated} 次</strong>
                </div>
                <div>
                  理论费用：<strong>¥{estimate.estimated_cost_cny}</strong>
                </div>
                <div>
                  模式：<strong>{estimate.offline_mode ? "离线占位" : "实网 API"}</strong>
                </div>
              </div>
            )}
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-300">
              {error}
            </div>
          )}
        </div>

        <div className="p-4 border-t border-[var(--border-color)] flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg border border-[var(--border-color)] text-sm hover:bg-[var(--surface-subtle)]"
          >
            取消
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={handleStart}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-sm font-medium"
          >
            {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            启动异步实验
          </button>
        </div>
      </div>
    </div>
  );
}
