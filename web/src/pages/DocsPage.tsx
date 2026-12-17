import { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  BarChart3,
  BookOpen,
  Bug,
  ChevronDown,
  GitCompare,
  LayoutDashboard,
  Loader2,
  Pencil,
  Plus,
  Search,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { apiDelete, apiGet } from "../lib/api";
import type { QaItem, QaListResponse, RouteTab } from "../lib/types";
import { STRATEGY_COLORS, VerdictBadge } from "../components/Badges";
import { QaEditorDrawer } from "../components/QaEditorDrawer";
import { Button } from "../components/ui/Button";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { CodeBlock, SimpleMarkdown } from "../components/ui/SimpleMarkdown";

interface DocsPageProps {
  readonly: boolean;
  initialSection?: "guide" | "qa";
  onSectionChange?: (section: "guide" | "qa") => void;
  onNavigate: (tab: RouteTab) => void;
  onOpenNewRun: () => void;
}

const VIEW_CARDS: Array<{
  tab: RouteTab;
  title: string;
  desc: string;
  icon: typeof LayoutDashboard;
}> = [
  {
    tab: "overview",
    title: "总览 Overview",
    desc: "查看核心 KPI、H1–H3 假设结论、质量-延迟-成本气泡图（点击气泡直接下钻）与 E1 实验主表。",
    icon: LayoutDashboard,
  },
  {
    tab: "analysis",
    title: "深入分析 Analysis",
    desc: "查看 E1/E5 配对 Bootstrap 森林图、E2 重排池双轴收益-延迟曲线，以及 E4 分层切片对比。",
    icon: BarChart3,
  },
  {
    tab: "compare",
    title: "跨 Run 对比 Diff",
    desc: "对比任意两次已完成快照的指标增量、逐条 Query 胜/平/负分布及回归详情。",
    icon: GitCompare,
  },
  {
    tab: "badcases",
    title: "Bad Case 下钻",
    desc: "按自动根因（召回遗漏 / 重排掉分 / RRF 拖累 / 排序靠后）筛选样本，查看 Top-K 召回与 Gold 分块。",
    icon: Bug,
  },
  {
    tab: "runs",
    title: "实验与日志 Runs",
    desc: "管理历史快照、实时订阅 SSE 进度与 trace 日志流、中止运行或手动将候选快照「设为基线」。",
    icon: Terminal,
  },
];

const STRATEGY_ITEMS = [
  {
    key: "S0",
    name: "BM25 稀疏检索",
    desc: "零 API 成本，对精确术语、专有名词匹配强，适合作为基准线。",
  },
  {
    key: "S1",
    name: "稠密向量检索",
    desc: "基于 Embedding 语义相似度，对口语化、同义改写提问召回提升明显。",
  },
  {
    key: "S2",
    name: "RRF 混合融合",
    desc: "通过倒数排名融合 S0 与 S1 的结果列表，兼顾精确匹配与语义泛化。",
  },
  {
    key: "S3",
    name: "重排精排（Rerank）",
    desc: "对前 rerank_pool 个候选做 Cross-Encoder 精排，准确率最高但会增加延迟与成本。",
  },
];

const CLI_CHEATSHEET = [
  {
    title: "环境体检（只读零副作用）",
    code: ".venv/bin/rb doctor --json",
  },
  {
    title: "启动交互式评测台（B 档）",
    code: ".venv/bin/rb serve --host 127.0.0.1 --port 8765",
  },
  {
    title: "启动只读演示模式（A 档）",
    code: ".venv/bin/rb serve --host 127.0.0.1 --port 8765 --readonly",
  },
  {
    title: "复现完整评测报告（含离线降级）",
    code: ".venv/bin/python -m rb.report --config configs/default.json",
  },
  {
    title: "启动 stdio MCP Server（12 工具）",
    code: ".venv/bin/rb-mcp",
  },
  {
    title: "运行全量工程门禁与测试",
    code: ".venv/bin/python scripts/selftest.py",
  },
];

export function DocsPage({
  readonly,
  initialSection,
  onSectionChange,
  onNavigate,
  onOpenNewRun,
}: DocsPageProps) {
  const [section, setSection] = useState<"guide" | "qa">(initialSection || "guide");
  const [qaItems, setQaItems] = useState<QaItem[]>([]);
  const [categories, setCategories] = useState<string[]>([
    "环境与启动",
    "实验与运行",
    "指标与结论",
    "故障排查",
    "其他",
  ]);
  const [loadingQa, setLoadingQa] = useState(true);
  const [qaError, setQaError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<QaItem | null>(null);

  useEffect(() => {
    if (initialSection) setSection(initialSection);
  }, [initialSection]);

  useEffect(() => {
    let cancelled = false;
    setLoadingQa(true);
    apiGet<QaListResponse>("/api/v1/qa")
      .then((res) => {
        if (cancelled) return;
        setQaItems(res.items);
        if (res.categories?.length) setCategories(res.categories);
        if (res.items.length > 0) {
          setExpandedIds((prev) =>
            Object.keys(prev).length > 0 ? prev : { [res.items[0].id]: true }
          );
        }
        setQaError(null);
      })
      .catch((err: Error) => {
        if (!cancelled) setQaError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoadingQa(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function switchSection(next: "guide" | "qa") {
    setSection(next);
    onSectionChange?.(next);
  }

  const allCategoryNames = useMemo(() => {
    const set = new Set(categories);
    for (const item of qaItems) {
      if (item.category) set.add(item.category);
    }
    return Array.from(set);
  }, [categories, qaItems]);

  const categoryCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const item of qaItems) {
      const cat = item.category || "其他";
      counts[cat] = (counts[cat] || 0) + 1;
    }
    return counts;
  }, [qaItems]);

  const filteredQa = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return qaItems.filter((item) => {
      const matchCat = categoryFilter === "all" || item.category === categoryFilter;
      if (!matchCat) return false;
      if (!q) return true;
      return (
        item.question.toLowerCase().includes(q) ||
        item.answer.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q)
      );
    });
  }, [qaItems, categoryFilter, searchQuery]);

  function toggleExpand(id: string) {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  async function handleDelete(id: string) {
    setDeletingId(id);
    setQaError(null);
    try {
      await apiDelete(`/api/v1/qa/${encodeURIComponent(id)}`);
      setQaItems((prev) => prev.filter((item) => item.id !== id));
      setConfirmDeleteId(null);
    } catch (err) {
      setQaError(err instanceof Error ? err.message : "删除失败");
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div className="space-y-5">
      <div className="panel p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="w-9 h-9 rounded-lg bg-blue-600/10 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
            <BookOpen className="w-4 h-4" />
          </div>
          <div>
            <h1 className="text-base font-semibold">使用文档 & 常见 QA</h1>
            <p className="text-xs text-[var(--text-muted)] mt-0.5">
              快速上手 retrieval-bench 评测台，并查阅与沉淀常见问题及解决方法
            </p>
          </div>
        </div>

        <SegmentedControl
          value={section}
          onChange={switchSection}
          size="md"
          ariaLabel="切换使用引导或常见 QA"
          options={[
            { value: "guide", label: "使用引导" },
            { value: "qa", label: `常见 QA (${qaItems.length})` },
          ]}
        />
      </div>

      {section === "guide" ? (
        <div className="space-y-5">
          <div className="panel p-4 space-y-3">
            <div>
              <h2 className="text-sm font-semibold">4 步快速上手</h2>
              <p className="text-xs text-[var(--text-muted)] mt-0.5">
                推荐按以下路径完成基线查看、对比验证与 Bad Case 归因
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {[
                {
                  step: "01",
                  title: "查看基线总览",
                  desc: "在顶部选择快照，在总览页确认最优策略、H1–H3 结论与延迟成本分布。",
                  actionLabel: "前往总览",
                  onAction: () => onNavigate("overview"),
                },
                {
                  step: "02",
                  title: "分析显著性与切片",
                  desc: "查看配对 Bootstrap 置信区间、重排池拐点及术语/口语分层表现。",
                  actionLabel: "深入分析",
                  onAction: () => onNavigate("analysis"),
                },
                {
                  step: "03",
                  title: readonly ? "跨 Run 对比差异" : "新建实验或对比",
                  desc: readonly
                    ? "选择 Baseline 与 Candidate 两个快照，对比策略增量与逐条回归。"
                    : "点击右上角「新建实验」触发隔离运行，再通过 Diff 页对比基线差异。",
                  actionLabel: readonly ? "打开对比" : "新建实验",
                  onAction: () => (readonly ? onNavigate("compare") : onOpenNewRun()),
                },
                {
                  step: "04",
                  title: "下钻 Bad Case 排障",
                  desc: "按根因定位失分 Query，对照 S0–S3 Top-K 召回文本与标准答案所在分块。",
                  actionLabel: "下钻排查",
                  onAction: () => onNavigate("badcases"),
                },
              ].map((item) => (
                <div
                  key={item.step}
                  className="rounded-xl border border-[var(--border-color)] bg-[var(--surface-bg)] p-3.5 flex flex-col justify-between gap-3"
                >
                  <div>
                    <div className="text-[11px] font-mono font-semibold text-blue-600 dark:text-blue-400">
                      STEP {item.step}
                    </div>
                    <div className="mt-1 text-sm font-semibold">{item.title}</div>
                    <p className="mt-1 text-xs text-[var(--text-muted)] leading-relaxed">{item.desc}</p>
                  </div>
                  <div>
                    <Button variant="ghost" size="xs" onClick={item.onAction} className="-ml-2 text-blue-600 dark:text-blue-400">
                      {item.actionLabel}
                      <ArrowRight className="w-3 h-3" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="panel p-4 space-y-3">
            <h2 className="text-sm font-semibold">5 大视图导览</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {VIEW_CARDS.map((card) => {
                const Icon = card.icon;
                return (
                  <div
                    key={card.tab}
                    className="rounded-xl border border-[var(--border-color)] p-3.5 flex flex-col justify-between gap-2.5 hover:border-[var(--border-strong)] transition-colors"
                  >
                    <div className="space-y-1.5">
                      <div className="flex items-center gap-2">
                        <Icon className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
                        <span className="text-sm font-semibold">{card.title}</span>
                      </div>
                      <p className="text-xs text-[var(--text-muted)] leading-relaxed">{card.desc}</p>
                    </div>
                    <div className="flex justify-end">
                      <Button variant="secondary" size="xs" onClick={() => onNavigate(card.tab)}>
                        前往
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <div className="panel p-4 space-y-3">
              <h2 className="text-sm font-semibold">四种检索策略（S0–S3）</h2>
              <div className="space-y-2.5">
                {STRATEGY_ITEMS.map((s) => (
                  <div
                    key={s.key}
                    className="rounded-lg border border-[var(--border-color)] bg-[var(--surface-bg)] p-3"
                  >
                    <div className="flex items-center gap-2 text-xs font-semibold">
                      <span
                        className="w-2.5 h-2.5 rounded-full shrink-0"
                        style={{ backgroundColor: STRATEGY_COLORS[s.key] }}
                      />
                      <span>{s.key} · {s.name}</span>
                    </div>
                    <p className="mt-1 text-xs text-[var(--text-muted)] leading-relaxed">{s.desc}</p>
                  </div>
                ))}
              </div>
            </div>

            <div className="panel p-4 space-y-3">
              <h2 className="text-sm font-semibold">核心指标、统计判定与运行模式</h2>
              <div className="space-y-2 text-xs text-[var(--text-muted)] leading-relaxed">
                <div>
                  <strong className="text-[var(--text-primary)]">Recall@k / MRR@k / nDCG@k：</strong>
                  分别衡量 Top-k 是否召回、首个命中排位倒数以及按去重首次命中增益计算的排序质量。
                </div>
                <div>
                  <strong className="text-[var(--text-primary)]">e2e P95 (ms)：</strong>
                  端到端请求延迟的 95 分位数（包含向量化、检索与重排耗时）。
                </div>
                <div>
                  <strong className="text-[var(--text-primary)]">A 档（只读）vs B 档（交互）：</strong>
                  侧栏底部显示当前模式；<code className="inline-code">--readonly</code> 会禁用新建实验、基线发布与 QA 写入。
                </div>
              </div>
              <div className="pt-2 border-t border-[var(--border-color)] space-y-2">
                <div className="text-xs font-semibold text-[var(--text-primary)]">
                  配对 Bootstrap 统计判定（业务等价阈值 ±0.03）
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs text-[var(--text-muted)]">
                  <div className="flex items-start gap-2">
                    <VerdictBadge verdict="significant" />
                    <span>95% CI 完全跨过 ±0.03，显著有效差异</span>
                  </div>
                  <div className="flex items-start gap-2">
                    <VerdictBadge verdict="small_effect" />
                    <span>统计学显著但幅值未跨过 ±0.03</span>
                  </div>
                  <div className="flex items-start gap-2">
                    <VerdictBadge verdict="equivalent" />
                    <span>95% CI 完全落入 [-0.03, +0.03] 内</span>
                  </div>
                  <div className="flex items-start gap-2">
                    <VerdictBadge verdict="inconclusive" />
                    <span>置信区间同时跨零点与阈值，样本不足</span>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="panel p-4 space-y-3">
            <div>
              <h2 className="text-sm font-semibold">常用 CLI 命令速查</h2>
              <p className="text-xs text-[var(--text-muted)] mt-0.5">
                所有命令均支持在项目根目录执行，点击右上角即可复制
              </p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {CLI_CHEATSHEET.map((item) => (
                <div key={item.title} className="space-y-1.5">
                  <div className="text-xs font-medium text-[var(--text-primary)]">{item.title}</div>
                  <CodeBlock code={item.code} lang="bash" />
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="panel p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="relative flex-1 min-w-[220px] max-w-md">
                <Search className="w-4 h-4 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="搜索问题或解决方法..."
                  className="w-full h-9 pl-9 pr-8 rounded-lg border border-[var(--border-color)] bg-[var(--surface-bg)] text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)]/70 focus:outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/30"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery("")}
                    aria-label="清空搜索"
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              {!readonly && (
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    setEditingItem(null);
                    setDrawerOpen(true);
                  }}
                >
                  <Plus className="w-3.5 h-3.5" />
                  新增 QA
                </Button>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setCategoryFilter("all")}
                className={`h-7 px-2.5 rounded-full text-xs font-medium border transition-colors inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                  categoryFilter === "all"
                    ? "bg-blue-600 text-white border-blue-600 shadow-xs"
                    : "bg-[var(--surface-card)] border-[var(--border-color)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-subtle)]"
                }`}
              >
                全部 ({qaItems.length})
              </button>
              {allCategoryNames.map((cat) => {
                const cnt = categoryCounts[cat] || 0;
                const active = categoryFilter === cat;
                return (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategoryFilter(cat)}
                    className={`h-7 px-2.5 rounded-full text-xs font-medium border transition-colors inline-flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                      active
                        ? "bg-blue-600 text-white border-blue-600 shadow-xs"
                        : "bg-[var(--surface-card)] border-[var(--border-color)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--surface-subtle)]"
                    }`}
                  >
                    {cat} ({cnt})
                  </button>
                );
              })}
            </div>
          </div>

          {qaError && (
            <div className="panel p-4 text-xs text-rose-600 dark:text-rose-400">
              读取或操作 QA 失败：{qaError}（若刚更新代码，请重启 <code className="inline-code">rb serve</code> 以加载新接口）
            </div>
          )}

          {loadingQa ? (
            <div className="panel p-6 flex items-center justify-center gap-2 text-xs text-[var(--text-muted)]">
              <Loader2 className="w-4 h-4 animate-spin" />
              加载常见 QA 中...
            </div>
          ) : filteredQa.length === 0 ? (
            <div className="panel p-8 text-center space-y-3">
              <div className="text-sm font-medium">
                {qaItems.length === 0 ? "还没有记录任何 QA" : "未找到匹配的 QA 记录"}
              </div>
              <p className="text-xs text-[var(--text-muted)]">
                {qaItems.length === 0
                  ? "点击右上角「新增 QA」，将常见问题和解决方法沉淀到 docs/qa.json。"
                  : "尝试更换搜索关键词或重置分类筛选条件。"}
              </p>
              <div className="flex justify-center gap-2">
                {(searchQuery || categoryFilter !== "all") && (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      setSearchQuery("");
                      setCategoryFilter("all");
                    }}
                  >
                    清空筛选
                  </Button>
                )}
                {!readonly && qaItems.length === 0 && (
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => {
                      setEditingItem(null);
                      setDrawerOpen(true);
                    }}
                  >
                    <Plus className="w-3.5 h-3.5" />
                    新增 QA
                  </Button>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {filteredQa.map((item) => {
                const isOpen = Boolean(expandedIds[item.id] || searchQuery.trim());
                const confirming = confirmDeleteId === item.id;
                return (
                  <div key={item.id} className="panel overflow-hidden">
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() => toggleExpand(item.id)}
                      className="w-full px-4 py-3.5 flex items-center justify-between gap-3 text-left hover:bg-[var(--surface-subtle)]/50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35"
                    >
                      <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                        <span className="text-[11px] px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-color)] text-[var(--text-muted)] font-medium shrink-0">
                          {item.category}
                        </span>
                        <span className="text-sm font-semibold text-[var(--text-primary)]">
                          {item.question}
                        </span>
                      </div>
                      <div className="flex items-center gap-3 shrink-0">
                        <span className="hidden sm:inline text-[11px] text-[var(--text-muted)] tabular-nums">
                          更新于 {item.updated_at.slice(0, 10)}
                        </span>
                        <ChevronDown
                          className={`w-4 h-4 text-[var(--text-muted)] transition-transform duration-150 ${
                            isOpen ? "rotate-180" : ""
                          }`}
                        />
                      </div>
                    </button>

                    {isOpen && (
                      <div className="px-4 pb-4 pt-2 border-t border-[var(--border-color)] space-y-3">
                        <SimpleMarkdown content={item.answer} />

                        {!readonly && (
                          <div className="pt-2 border-t border-[var(--border-color)]/60 flex flex-wrap items-center justify-between gap-2">
                            <span className="text-[11px] text-[var(--text-muted)] font-mono">
                              ID: {item.id}
                            </span>
                            <div className="inline-flex items-center gap-2">
                              <Button
                                variant="secondary"
                                size="xs"
                                onClick={() => {
                                  setEditingItem(item);
                                  setDrawerOpen(true);
                                }}
                              >
                                <Pencil className="w-3 h-3" />
                                编辑
                              </Button>
                              {confirming ? (
                                <>
                                  <Button
                                    variant="danger"
                                    size="xs"
                                    disabled={deletingId === item.id}
                                    onClick={() => handleDelete(item.id)}
                                  >
                                    {deletingId === item.id ? "删除中..." : "确认删除"}
                                  </Button>
                                  <Button
                                    variant="ghost"
                                    size="xs"
                                    onClick={() => setConfirmDeleteId(null)}
                                  >
                                    取消
                                  </Button>
                                </>
                              ) : (
                                <Button
                                  variant="soft-danger"
                                  size="xs"
                                  onClick={() => setConfirmDeleteId(item.id)}
                                >
                                  <Trash2 className="w-3 h-3" />
                                  删除
                                </Button>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      <QaEditorDrawer
        open={drawerOpen}
        initialItem={editingItem}
        categories={allCategoryNames}
        onClose={() => setDrawerOpen(false)}
        onSaved={(savedItem, isNew) => {
          setDrawerOpen(false);
          setQaItems((prev) =>
            isNew ? [savedItem, ...prev] : prev.map((it) => (it.id === savedItem.id ? savedItem : it))
          );
          setExpandedIds((prev) => ({ ...prev, [savedItem.id]: true }));
        }}
      />
    </div>
  );
}
