import { useMemo, useState, type ReactNode } from "react";
import {
  BarChart3,
  BookOpen,
  Bug,
  ChevronLeft,
  ChevronRight,
  GitCompare,
  LayoutDashboard,
  Moon,
  Play,
  Sun,
  Terminal,
} from "lucide-react";
import type { HealthInfo, RouteTab, RunEntry } from "../lib/types";
import { buildRunOptions, StatusBadge } from "./Badges";
import { Button } from "./ui/Button";
import { Select } from "./ui/Select";

interface LayoutProps {
  tab: RouteTab;
  onTabChange: (tab: RouteTab) => void;
  runs: RunEntry[];
  selectedRunId: string;
  onSelectRun: (runId: string) => void;
  health: HealthInfo | null;
  dark: boolean;
  onToggleDark: () => void;
  onOpenNewRun: () => void;
  offlineMode?: boolean;
  children: ReactNode;
}

const NAV_ITEMS: Array<{ id: RouteTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: "overview", label: "总览 Overview", icon: LayoutDashboard },
  { id: "analysis", label: "深入分析 Analysis", icon: BarChart3 },
  { id: "compare", label: "跨 Run 对比 Diff", icon: GitCompare },
  { id: "badcases", label: "Bad Case 下钻", icon: Bug },
  { id: "runs", label: "实验与日志 Runs", icon: Terminal },
];

const DOCS_NAV_ITEM: { id: RouteTab; label: string; icon: typeof BookOpen } = {
  id: "docs",
  label: "使用文档 Docs",
  icon: BookOpen,
};

export function Layout({
  tab,
  onTabChange,
  runs,
  selectedRunId,
  onSelectRun,
  health,
  dark,
  onToggleDark,
  onOpenNewRun,
  offlineMode,
  children,
}: LayoutProps) {
  const [collapsed, setCollapsed] = useState(false);
  const currentRun = runs.find((r) => r.run_id === selectedRunId);
  const isReadonly = Boolean(health?.readonly);
  const runOptions = useMemo(() => buildRunOptions(runs), [runs]);

  return (
    <div className="min-h-screen flex bg-[var(--surface-bg)] text-[var(--text-primary)]">
      <aside
        className={`sticky top-0 h-screen shrink-0 border-r border-[var(--border-color)] bg-[var(--surface-card)] flex flex-col transition-all duration-200 ${
          collapsed ? "w-16" : "w-60"
        }`}
      >
        <div
          className={`h-14 px-3 flex items-center border-b border-[var(--border-color)] ${
            collapsed ? "justify-center" : "justify-between"
          }`}
        >
          {!collapsed && (
            <div className="flex items-center gap-2 min-w-0">
              <div className="w-7 h-7 rounded-lg bg-blue-600 text-white flex items-center justify-center text-xs font-bold shrink-0">
                RB
              </div>
              <div className="truncate">
                <div className="text-sm font-semibold truncate">retrieval-bench</div>
                <div className="text-[11px] text-[var(--text-muted)]">Phase 2 Workbench</div>
              </div>
            </div>
          )}
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => setCollapsed((v) => !v)}
            title={collapsed ? "展开侧栏" : "收起侧栏"}
            aria-label={collapsed ? "展开侧栏" : "收起侧栏"}
          >
            {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
          </Button>
        </div>

        <nav className="flex-1 p-2 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onTabChange(item.id)}
                className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                  collapsed ? "justify-center" : ""
                } ${
                  active
                    ? "bg-blue-600/10 text-blue-600 dark:text-blue-400"
                    : "text-[var(--text-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--text-primary)]"
                }`}
                title={item.label}
                aria-label={item.label}
              >
                <Icon className="w-4 h-4 shrink-0" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </button>
            );
          })}

          <div className="my-2 border-t border-[var(--border-color)]" />

          {(() => {
            const Icon = DOCS_NAV_ITEM.icon;
            const active = tab === DOCS_NAV_ITEM.id;
            return (
              <button
                type="button"
                onClick={() => onTabChange(DOCS_NAV_ITEM.id)}
                className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
                  collapsed ? "justify-center" : ""
                } ${
                  active
                    ? "bg-blue-600/10 text-blue-600 dark:text-blue-400"
                    : "text-[var(--text-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--text-primary)]"
                }`}
                title={DOCS_NAV_ITEM.label}
                aria-label={DOCS_NAV_ITEM.label}
              >
                <Icon className="w-4 h-4 shrink-0" />
                {!collapsed && <span className="truncate">{DOCS_NAV_ITEM.label}</span>}
              </button>
            );
          })()}
        </nav>

        <div
          className={`p-3 border-t border-[var(--border-color)] flex items-center gap-2 ${
            collapsed ? "justify-center" : "justify-between"
          }`}
        >
          {!collapsed && (
            <span className="text-[11px] px-2 py-0.5 rounded bg-[var(--surface-subtle)] text-[var(--text-muted)] whitespace-nowrap">
              {isReadonly ? "A 档 · 只读" : "B 档 · 交互"}
            </span>
          )}
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={onToggleDark}
            title={dark ? "切换浅色主题" : "切换深色主题"}
            aria-label={dark ? "切换浅色主题" : "切换深色主题"}
          >
            {dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
          </Button>
        </div>
      </aside>

      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-30 h-14 px-5 border-b border-[var(--border-color)] bg-[var(--surface-card)]/90 backdrop-blur-md flex items-center justify-between gap-4">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="text-xs font-medium text-[var(--text-muted)] shrink-0">快照</span>
            <Select
              value={selectedRunId}
              onChange={onSelectRun}
              options={runOptions}
              size="md"
              className="w-[230px] sm:w-[250px] shrink-0"
              menuClassName="w-[330px]"
              ariaLabel="选择实验快照"
              placeholder="暂无快照"
              renderValue={(opt) => (
                <span className="font-mono text-[13px] tabular-nums truncate">{opt.label}</span>
              )}
            />
            {currentRun && <StatusBadge status={currentRun.status} />}
            {currentRun?.is_baseline && (
              <span className="text-xs px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 border border-indigo-500/25 font-medium shrink-0 whitespace-nowrap">
                当前基线
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {!isReadonly && (
              <Button variant="primary" size="md" onClick={onOpenNewRun}>
                <Play className="w-3.5 h-3.5 fill-current" />
                新建实验
              </Button>
            )}
          </div>
        </header>

        <main className="flex-1 p-5 max-w-[1440px] w-full mx-auto space-y-5">
          {offlineMode && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-sm text-amber-800 dark:text-amber-200">
              ⚠️ 离线占位模式：当前快照未接入真实模型密钥，S1/S2 数值仅用于链路验证，S3 标记为 N/A。
            </div>
          )}
          {children}
        </main>
      </div>
    </div>
  );
}
