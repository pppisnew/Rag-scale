import { useEffect, useMemo, useState } from "react";
import { CheckCircle2, Database, Loader2 } from "lucide-react";
import { apiGet } from "../lib/api";
import type { BadCasesResult, QueryHitsDetail } from "../lib/types";
import { RootCauseBadge, STRATEGY_COLORS } from "../components/Badges";
import { Select } from "../components/ui/Select";

interface BadCasesPageProps {
  runId: string;
  initialQid?: string;
  initialBudget?: number;
  initialStrategy?: string;
}

export function BadCasesPage({
  runId,
  initialQid,
  initialBudget,
  initialStrategy,
}: BadCasesPageProps) {
  const [budget, setBudget] = useState(initialBudget || 512);
  const [strategy, setStrategy] = useState(initialStrategy || "S3");
  const [causeFilter, setCauseFilter] = useState("");
  const [listData, setListData] = useState<BadCasesResult | null>(null);
  const [selectedQid, setSelectedQid] = useState(initialQid || "");
  const [detail, setDetail] = useState<QueryHitsDetail | null>(null);
  const [activeStratTab, setActiveStratTab] = useState("S3");
  const [loadingList, setLoadingList] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);

  useEffect(() => {
    if (!runId) return;
    setLoadingList(true);
    const params = new URLSearchParams({
      budget: String(budget),
      strategy,
      limit: "100",
    });
    if (causeFilter) params.set("root_cause", causeFilter);
    apiGet<BadCasesResult>(`/api/v1/runs/${encodeURIComponent(runId)}/badcases?${params}`)
      .then((res) => {
        setListData(res);
        setSelectedQid((prev) => {
          if (prev && res.items.some((it) => it.qid === prev)) return prev;
          return res.items[0]?.qid || "";
        });
      })
      .finally(() => setLoadingList(false));
  }, [runId, budget, strategy, causeFilter]);

  useEffect(() => {
    if (!runId || !selectedQid) {
      setDetail(null);
      return;
    }
    setLoadingDetail(true);
    apiGet<QueryHitsDetail>(
      `/api/v1/runs/${encodeURIComponent(runId)}/queries/${encodeURIComponent(selectedQid)}/hits?budget=${budget}`
    )
      .then((res) => {
        setDetail(res);
        if (res.strategies[strategy]?.available) setActiveStratTab(strategy);
      })
      .finally(() => setLoadingDetail(false));
  }, [runId, selectedQid, budget]);

  const budgetOptions = useMemo(
    () =>
      [256, 512, 1024].map((b) => ({
        value: String(b),
        label: `${b} tokens`,
      })),
    []
  );

  const strategyOptions = useMemo(
    () =>
      ["S0", "S1", "S2", "S3"].map((s) => ({
        value: s,
        label: `排序主看 ${s}`,
        leading: (
          <span
            className="w-2 h-2 rounded-full shrink-0"
            style={{ backgroundColor: STRATEGY_COLORS[s] }}
          />
        ),
      })),
    []
  );

  return (
    <div className="space-y-4">
      <div className="panel p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setCauseFilter("")}
            className={`h-7 px-2.5 rounded-full text-xs font-medium border transition-colors inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
              causeFilter === ""
                ? "bg-blue-600 text-white border-blue-600 shadow-xs"
                : "bg-[var(--surface-card)] border-[var(--border-color)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-subtle)]"
            }`}
          >
            全部 ({listData ? Object.values(listData.cause_counts).reduce((a, b) => a + b, 0) : 0})
          </button>
          {listData &&
            Object.entries(listData.cause_counts).map(([cause, cnt]) => (
              <button
                key={cause}
                type="button"
                onClick={() => setCauseFilter(cause)}
                className={`h-7 px-2.5 rounded-full text-xs font-medium border transition-colors inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                  causeFilter === cause
                    ? "bg-blue-600 text-white border-blue-600 shadow-xs"
                    : "bg-[var(--surface-card)] border-[var(--border-color)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-subtle)]"
                }`}
              >
                {cause} ({cnt})
              </button>
            ))}
        </div>

        <div className="flex items-center gap-2 text-xs">
          <Select
            value={String(budget)}
            onChange={(v) => setBudget(Number(v))}
            options={budgetOptions}
            size="sm"
            align="right"
            className="w-[120px]"
            ariaLabel="选择分块档位"
          />
          <Select
            value={strategy}
            onChange={setStrategy}
            options={strategyOptions}
            size="sm"
            align="right"
            className="w-[140px]"
            ariaLabel="选择排序主看策略"
          />
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-5 panel p-3 max-h-[700px] overflow-y-auto space-y-1.5">
          {loadingList && <div className="p-4 text-xs text-[var(--text-muted)]">加载列表中...</div>}
          {!loadingList && listData && listData.items.length === 0 && (
            <div className="p-6 text-center text-xs text-[var(--text-muted)]">当前筛选条件下暂无样本</div>
          )}
          {listData?.items.map((item) => {
            const active = item.qid === selectedQid;
            return (
              <button
                key={item.qid}
                type="button"
                onClick={() => setSelectedQid(item.qid)}
                className={`w-full text-left p-2.5 rounded-lg border transition-colors ${
                  active
                    ? "border-blue-600 bg-blue-600/8"
                    : "border-transparent hover:bg-[var(--surface-subtle)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold tabular-nums">{item.qid}</span>
                    <RootCauseBadge cause={item.root_cause} />
                  </div>
                  <span className="text-xs font-semibold tabular-nums">
                    nDCG {item.target_ndcg10.toFixed(4)}
                  </span>
                </div>
                <div className="mt-1 text-xs line-clamp-2 text-[var(--text-primary)]">{item.query}</div>
                <div className="mt-1 text-[11px] text-[var(--text-muted)] tabular-nums">
                  {item.style} · {item.category} ·{" "}
                  {["S0", "S1", "S2", "S3"]
                    .filter((s) => item.scores[s])
                    .map((s) => `${s}:${item.scores[s]["ndcg@10"].toFixed(2)}`)
                    .join(" | ")}
                </div>
              </button>
            );
          })}
        </div>

        <div className="lg:col-span-7 panel p-4 space-y-4 max-h-[700px] overflow-y-auto">
          {loadingDetail && (
            <div className="flex items-center gap-2 text-xs text-[var(--text-muted)]">
              <Loader2 className="w-4 h-4 animate-spin" />
              读取 / 回放 Top-10 召回明细中...
            </div>
          )}

          {detail && (
            <>
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-base font-bold">{detail.qid}</span>
                    <RootCauseBadge cause={detail.root_cause} />
                    <span className="text-[11px] px-2 py-0.5 rounded bg-[var(--surface-subtle)] text-[var(--text-muted)] inline-flex items-center gap-1">
                      <Database className="w-3 h-3" />
                      {detail.source === "snapshot" ? "快照明细" : detail.source === "cache_replay" ? "SQLite 缓存零费回放" : detail.source}
                    </span>
                  </div>
                  <span className="text-xs text-[var(--text-muted)]">{detail.lang} · {detail.style} · {detail.category}</span>
                </div>
                <p className="text-sm font-medium">{detail.query}</p>
                <div className="rounded-lg bg-emerald-500/8 border border-emerald-500/25 p-2.5 space-y-1">
                  <div className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">Gold 标准答案片段（{detail.gold.length} 段）</div>
                  {detail.gold.map((g, i) => (
                    <div key={i} className="text-xs leading-relaxed">
                      <span className="font-mono text-[11px] mr-1">[{i}]</span>
                      {g}
                    </div>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-4 gap-2 text-xs tabular-nums">
                {["S0", "S1", "S2", "S3"].map((s) => {
                  const sc = detail.scores[s];
                  const active = activeStratTab === s;
                  return (
                    <button
                      key={s}
                      type="button"
                      onClick={() => setActiveStratTab(s)}
                      className={`p-2 rounded-lg border text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                        active
                          ? "border-blue-600 bg-blue-600/8"
                          : "border-[var(--border-color)] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)]/50"
                      }`}
                    >
                      <div className="flex items-center gap-1.5 font-semibold">
                        <span className="w-2 h-2 rounded-full" style={{ backgroundColor: STRATEGY_COLORS[s] }} />
                        {s}
                      </div>
                      <div className="mt-1 text-sm font-bold">
                        {sc?.["ndcg@10"] !== undefined ? Number(sc["ndcg@10"]).toFixed(4) : "N/A"}
                      </div>
                      <div className="text-[10px] text-[var(--text-muted)]">
                        R@10 {sc?.["recall@10"] !== undefined ? Number(sc["recall@10"]).toFixed(2) : "-"}
                      </div>
                    </button>
                  );
                })}
              </div>

              <div className="space-y-2">
                <div className="text-xs font-semibold text-[var(--text-muted)]">
                  {activeStratTab} 实际召回 Top-K 分块
                </div>
                {detail.strategies[activeStratTab]?.available === false ? (
                  <div className="text-xs p-3 rounded-lg bg-amber-500/10 text-amber-700 dark:text-amber-300">
                    回放未就绪：{detail.strategies[activeStratTab]?.reason}
                  </div>
                ) : (
                  detail.strategies[activeStratTab]?.hits.map((h) => {
                    const isHit = h.matched_golds.length > 0;
                    return (
                      <div
                        key={`${h.rank}-${h.chunk_id}`}
                        className={`rounded-lg border p-2.5 text-xs space-y-1 ${
                          isHit
                            ? "border-emerald-500/40 bg-emerald-500/5"
                            : "border-[var(--border-color)] bg-[var(--surface-bg)]"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 tabular-nums">
                          <div className="flex items-center gap-2 font-medium">
                            <span className="px-1.5 py-0.5 rounded bg-[var(--surface-subtle)]">#{h.rank}</span>
                            <span>{h.chunk_id}</span>
                            {isHit && (
                              <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300 font-semibold">
                                <CheckCircle2 className="w-3.5 h-3.5" />
                                命中 gold {h.matched_golds.join(",")}
                              </span>
                            )}
                          </div>
                          <span className="text-[var(--text-muted)]">score {h.score.toFixed(4)}</span>
                        </div>
                        {h.title_path && <div className="text-[11px] text-[var(--text-muted)]">{h.title_path}</div>}
                        <p className="text-xs text-[var(--text-primary)] line-clamp-4 whitespace-pre-wrap">{h.text}</p>
                      </div>
                    );
                  })
                )}
              </div>

              {detail.gold_chunks.length > 0 && (
                <div className="space-y-2 pt-2 border-t border-[var(--border-color)]">
                  <div className="text-xs font-semibold text-[var(--text-muted)]">
                    正确答案实际所在分块（对照排障）
                  </div>
                  {detail.gold_chunks.map((gc) => (
                    <div key={gc.chunk_id} className="rounded-lg border border-[var(--border-color)] p-2.5 text-xs space-y-1">
                      <div className="flex justify-between font-medium">
                        <span>{gc.chunk_id}</span>
                        <span className="text-[var(--text-muted)]">包含 gold [{gc.matched_golds.join(",")}]</span>
                      </div>
                      <div className="text-[11px] text-[var(--text-muted)]">{gc.title_path}</div>
                      <p className="line-clamp-3 text-[var(--text-muted)] whitespace-pre-wrap">{gc.text}</p>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
