import type { RunEntry } from "../lib/types";
import type { SelectOption } from "./ui/Select";

export const STRATEGY_COLORS: Record<string, string> = {
  S0: "#64748b",
  S1: "#2563eb",
  S2: "#10b981",
  S3: "#e11d48",
  E2: "#8b5cf6",
};

export const STATUS_DOT_COLORS: Record<string, string> = {
  completed: "bg-emerald-500",
  running: "bg-blue-500",
  pending: "bg-blue-400",
  failed_stale: "bg-amber-500",
  failed: "bg-rose-500",
  cancelled: "bg-slate-400",
};

export function VerdictBadge({ verdict }: { verdict: string }) {
  const styles: Record<string, string> = {
    significant: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30",
    small_effect: "bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/30",
    equivalent: "bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30",
    inconclusive: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30",
  };
  const cls = styles[verdict] || styles.equivalent;
  return (
    <span className={`inline-flex items-center whitespace-nowrap shrink-0 rounded-full border px-2 py-0.5 text-xs font-medium ${cls}`}>
      {verdict}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    completed: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/25",
    running: "bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/25 animate-pulse",
    pending: "bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/25",
    failed_stale: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/25",
    failed: "bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/25",
    cancelled: "bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/25",
  };
  const dotCls = STATUS_DOT_COLORS[status] || STATUS_DOT_COLORS.cancelled;
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap shrink-0 rounded-full border px-2 py-0.5 text-xs font-medium ${
        styles[status] || styles.cancelled
      }`}
    >
      <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotCls}`} />
      {status}
    </span>
  );
}

export function RootCauseBadge({ cause }: { cause: string }) {
  const styles: Record<string, string> = {
    "召回遗漏": "bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30",
    "重排掉分": "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30",
    "RRF 拖累": "bg-purple-500/15 text-purple-700 dark:text-purple-300 border-purple-500/30",
    "排序靠后": "bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/30",
    "正常命中": "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30",
  };
  return (
    <span className={`inline-flex items-center whitespace-nowrap shrink-0 rounded-md border px-2 py-0.5 text-xs font-medium ${styles[cause] || styles["排序靠后"]}`}>
      {cause}
    </span>
  );
}

export function buildRunOptions(runs: RunEntry[]): SelectOption[] {
  return runs.map((r) => {
    const dotCls = STATUS_DOT_COLORS[r.status] || STATUS_DOT_COLORS.cancelled;
    const meta = [
      r.status,
      r.exp || "all",
      r.offline_mode ? "离线" : "实网",
      r.created_at ? r.created_at.slice(0, 19).replace("T", " ") : undefined,
    ]
      .filter(Boolean)
      .join(" · ");

    return {
      value: r.run_id,
      label: r.run_id,
      title: r.run_id,
      leading: (
        <span
          className={`w-2 h-2 rounded-full shrink-0 ${dotCls} ${
            r.status === "running" ? "animate-pulse" : ""
          }`}
        />
      ),
      badge: r.is_baseline ? (
        <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 border border-indigo-500/25 font-medium shrink-0">
          基线
        </span>
      ) : undefined,
      description: meta,
    };
  });
}
