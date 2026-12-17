import { useState, type ReactNode } from "react";
import {
  BarChart3,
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
import { StatusBadge } from "./Badges";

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

  return (
    <div className="min-h-screen flex bg-[var(--surface-bg)] text-[var(--text-primary)]">
      <aside
        className={`shrink-0 border-r border-[var(--border-color)] bg-[var(--surface-card)] flex flex-col transition-all duration-200 ${
          collapsed ? "w-16" : "w-60"
        }`}
      >
        <div className="h-14 px-3 flex items-center justify-between border-b border-[var(--border-color)]">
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
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            className="p-1.5 rounded-md hover:bg-[var(--surface-subtle)] text-[var(--text-muted)]"
            title={collapsed ? "展开侧栏" : "收起侧栏"}
          >
            {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
          </button>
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
                className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-sm font-medium transition-colors ${
                  active
                    ? "bg-blue-600/10 text-blue-600 dark:text-blue-400"
                    : "text-[var(--text-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--text-primary)]"
                }`}
                title={item.label}
              >
                <Icon className="w-4 h-4 shrink-0" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </button>
            );
          })}
        </nav>

        <div className="p-3 border-t border-[var(--border-color)] flex items-center justify-between gap-2">
          {!collapsed && (
            <span className="text-[11px] px-2 py-0.5 rounded bg-[var(--surface-subtle)] text-[var(--text-muted)]">
              {isReadonly ? "A 档 · 只读" : "B 档 · 交互"}
            </span>
          )}
          <button
            type="button"
            onClick={onToggleDark}
            className="p-1.5 rounded-md hover:bg-[var(--surface-subtle)] text-[var(--text-muted)]"
            title={dark ? "切换浅色主题" : "切换深色主题"}
          >
            {dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
          </button>
        </div>
      </aside>

      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-14 px-5 border-b border-[var(--border-color)] bg-[var(--surface-card)] flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <label className="text-xs font-medium text-[var(--text-muted)] shrink-0">快照</label>
            <select
              value={selectedRunId}
              onChange={(e) => onSelectRun(e.target.value)}
              className="text-sm rounded-lg border border-[var(--border-color)] bg-[var(--surface-bg)] px-2.5 py-1.5 max-w-[280px] tabular-nums"
            >
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} {r.is_baseline ? "★ Baseline" : ""} ({r.status})
                </option>
              ))}
            </select>
            {currentRun && <StatusBadge status={currentRun.status} />}
            {currentRun?.is_baseline && (
              <span className="text-xs px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 font-medium">
                当前基线
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            {!isReadonly && (
              <button
                type="button"
                onClick={onOpenNewRun}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium shadow-xs transition-colors"
              >
                <Play className="w-3.5 h-3.5" />
                新建实验
              </button>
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
