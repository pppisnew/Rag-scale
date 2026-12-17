import { useEffect, useMemo, useState } from "react";
import { Check, Loader2, Play, ShieldAlert, X } from "lucide-react";
import { apiGet, apiPost } from "../lib/api";
import type { ConfigItem, RunEntry, RunEstimate } from "../lib/types";
import { Button } from "./ui/Button";
import { SegmentedControl } from "./ui/SegmentedControl";
import { Select } from "./ui/Select";

interface NewRunDrawerProps {
  open: boolean;
  onClose: () => void;
  onStarted: (run: RunEntry) => void;
}

const ALL_BUDGETS = [256, 512, 1024];

const EXP_OPTIONS = [
  { value: "all", label: "ALL" },
  { value: "e1", label: "E1" },
  { value: "e2", label: "E2" },
  { value: "e4", label: "E4" },
  { value: "e5", label: "E5" },
];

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
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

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

  const configOptions = useMemo(() => {
    const list: Array<{ path: string; budgets?: number[]; rerank_pool?: number }> = configs.length
      ? configs
      : [{ path: "configs/default.json" }];
    return list.map((c) => {
      const descParts: string[] = [];
      if (c.budgets?.length) descParts.push(`budgets: ${c.budgets.join("/")}`);
      if (c.rerank_pool) descParts.push(`pool: ${c.rerank_pool}`);
      return {
        value: c.path,
        label: c.path,
        description: descParts.length ? descParts.join(" · ") : undefined,
      };
    });
  }, [configs]);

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
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-md bg-[var(--surface-card)] h-full border-l border-[var(--border-color)] flex flex-col shadow-2xl">
        <div className="h-14 px-5 border-b border-[var(--border-color)] flex items-center justify-between">
          <h2 className="text-base font-semibold">发起新实验（独立快照）</h2>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={onClose}
            title="关闭"
            aria-label="关闭抽屉"
          >
            <X className="w-4 h-4" />
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-xs text-blue-800 dark:text-blue-200 flex gap-2">
            <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
            <span className="leading-relaxed">
              默认仅写入独立 <code className="inline-code">out/runs/&lt;run_id&gt;/</code>，绝不覆盖当前冻结的{" "}
              <code className="inline-code">v1.0</code> 基线报告；需手动点击「设为当前基线」才发布。
            </span>
          </div>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">基础配置文件</label>
            <Select
              value={configPath}
              onChange={(nextPath) => {
                setConfigPath(nextPath);
                const found = configs.find((c) => c.path === nextPath);
                if (found?.budgets?.length) setBudgets(found.budgets);
                if (found?.rerank_pool) setRerankPool(found.rerank_pool);
              }}
              options={configOptions}
              size="md"
              placeholder="选择配置文件"
              ariaLabel="基础配置文件"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">
              实验范围 (<code className="inline-code">--exp</code>)
            </label>
            <SegmentedControl
              value={exp}
              onChange={setExp}
              options={EXP_OPTIONS}
              fullWidth
              size="sm"
              ariaLabel="实验范围"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">分块档位覆写</label>
            <div className="flex flex-wrap gap-2">
              {ALL_BUDGETS.map((b) => {
                const active = budgets.includes(b);
                return (
                  <button
                    key={b}
                    type="button"
                    aria-pressed={active}
                    onClick={() => toggleBudget(b)}
                    className={`h-8 px-3 rounded-lg text-xs font-medium border transition-colors inline-flex items-center gap-1.5 tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                      active
                        ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900 border-transparent shadow-xs"
                        : "bg-[var(--surface-card)] border-[var(--border-color)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-subtle)]"
                    }`}
                  >
                    {active && <Check className="w-3.5 h-3.5" />}
                    {b} tokens
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            <div className="flex justify-between text-xs mb-1.5">
              <span className="font-medium text-[var(--text-muted)]">
                S3 重排池 (<code className="inline-code">rerank_pool</code>)
              </span>
              <span className="font-semibold tabular-nums">{rerankPool}</span>
            </div>
            <input
              type="range"
              min={5}
              max={100}
              step={5}
              value={rerankPool}
              onChange={(e) => setRerankPool(Number(e.target.value))}
              className="w-full accent-blue-600 cursor-pointer"
            />
          </div>

          <div
            onClick={() => setFreshLatency((v) => !v)}
            className="flex items-center justify-between gap-3 p-3 rounded-lg border border-[var(--border-color)] hover:border-[var(--border-strong)] cursor-pointer transition-colors"
          >
            <div>
              <div className="text-sm font-medium">
                强制重测真实 API 延迟 (<code className="inline-code">--fresh-latency</code>)
              </div>
              <div className="text-xs text-[var(--text-muted)] mt-0.5">关闭延迟缓存复用，重新串行采样 e2e_ms</div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={freshLatency}
              aria-label="强制重测真实 API 延迟"
              onClick={(e) => {
                e.stopPropagation();
                setFreshLatency((v) => !v);
              }}
              className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                freshLatency ? "bg-blue-600" : "bg-slate-300 dark:bg-slate-700"
              }`}
            >
              <span
                className={`inline-block h-4 w-4 rounded-full bg-white shadow-xs transition-transform ${
                  freshLatency ? "translate-x-4" : "translate-x-0.5"
                }`}
              />
            </button>
          </div>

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
          <Button variant="secondary" size="md" onClick={onClose}>
            取消
          </Button>
          <Button
            variant="primary"
            size="md"
            disabled={submitting}
            onClick={handleStart}
          >
            {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4 fill-current" />}
            启动异步实验
          </Button>
        </div>
      </div>
    </div>
  );
}
