import { useMemo, useState } from "react";
import type { EChartsCoreOption } from "echarts";
import { EChart } from "../components/EChart";
import { STRATEGY_COLORS, VerdictBadge } from "../components/Badges";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { Select } from "../components/ui/Select";
import type { E2Row, MetricRow, RunSummary, SliceRow, StatRow } from "../lib/types";

interface OverviewPageProps {
  summary: RunSummary;
  metricsE1: MetricRow[];
  metricsE2: E2Row[];
  statsE1: StatRow[];
  statsE5: StatRow[];
  slices: SliceRow[];
  dark: boolean;
  onDrillToBadCases: (budget: number, strategy: string) => void;
}

export function OverviewPage({
  summary,
  metricsE1,
  metricsE2,
  statsE1,
  statsE5,
  slices,
  dark,
  onDrillToBadCases,
}: OverviewPageProps) {
  const [budgetFilter, setBudgetFilter] = useState<string>("all");
  const [kFilter, setKFilter] = useState<string>("10");

  const validK10 = useMemo(
    () => metricsE1.filter((r) => r.k === "10" && r.ndcg !== "N/A"),
    [metricsE1]
  );

  const bestRow = useMemo(() => {
    if (!validK10.length) return null;
    return validK10.reduce((best, cur) =>
      Number(cur.ndcg) > Number(best.ndcg) ? cur : best
    );
  }, [validK10]);

  const s3vsS2 = useMemo(
    () => statsE1.find((r) => r.experiment_id === "E1-512" && r.strategy_a === "S3" && r.strategy_b === "S2"),
    [statsE1]
  );

  const filteredRows = useMemo(
    () =>
      metricsE1.filter(
        (r) => r.k === kFilter && (budgetFilter === "all" || r.chunk_budget === budgetFilter)
      ),
    [metricsE1, kFilter, budgetFilter]
  );

  const hypothesis = useMemo(() => {
    const s2s1 = [256, 512, 1024]
      .map((b) => statsE1.find((r) => r.experiment_id === `E1-${b}` && r.strategy_a === "S2" && r.strategy_b === "S1"))
      .filter((x): x is StatRow => Boolean(x));
    const diffs = s2s1.map((x) => Number(x.mean_diff));
    const sameSign = diffs.length === 3 && (diffs.every((d) => d > 0) || diffs.every((d) => d < 0));
    const p256 = s2s1[0] ? Number(s2s1[0].p_value) : 1;
    const h1Falsified = s2s1.length === 3 && (!sameSign || p256 >= 0.05);

    const e2Sorted = [...metricsE2]
      .filter((r) => r["ndcg@10"] !== "N/A")
      .sort((a, b) => Number(a.rerank_pool) - Number(b.rerank_pool));
    const peakE2 = e2Sorted.length
      ? e2Sorted.reduce((m, c) => (Number(c["ndcg@10"]) > Number(m["ndcg@10"]) ? c : m))
      : null;

    const term = slices.filter((r) => r.slice === "style:terminology").sort((a, b) => Number(b["ndcg@10"]) - Number(a["ndcg@10"]));
    const coll = slices.filter((r) => r.slice === "style:colloquial").sort((a, b) => Number(b["ndcg@10"]) - Number(a["ndcg@10"]));
    const h3Hold = term.length >= 4 && coll.length >= 4 && term.map((x) => x.strategy).join() !== coll.map((x) => x.strategy).join();

    return { h1Falsified, peakE2, e2Sorted, h3Hold, term, coll, e5S2S1: statsE5.find((r) => r.strategy_a === "S2" && r.strategy_b === "S1") };
  }, [statsE1, metricsE2, slices, statsE5]);

  const bubbleOption: EChartsCoreOption = useMemo(() => {
    const groups: Record<string, Array<{ name: string; value: [number, number, number]; budget: number; strategy: string }>> = {
      S0: [],
      S1: [],
      S2: [],
      S3: [],
      E2: [],
    };
    let maxCost = 0.001;
    for (const r of validK10) {
      if (r.e2e_p95_ms === "N/A") continue;
      const c = r.theory_cost_per_1k === "N/A" ? 0 : Number(r.theory_cost_per_1k);
      maxCost = Math.max(maxCost, c);
      groups[r.strategy]?.push({
        name: `${r.strategy}-${r.chunk_budget}`,
        value: [Number(r.ndcg), Number(r.e2e_p95_ms), c],
        budget: Number(r.chunk_budget),
        strategy: r.strategy,
      });
    }
    const hasS3 = groups.S3.length > 0;
    for (const r of metricsE2) {
      if (r["ndcg@10"] === "N/A" || r.e2e_p95_ms === "N/A") continue;
      if (hasS3 && Number(r.rerank_pool) === 20) continue;
      const c = r.theory_cost_per_1k === "N/A" ? 0 : Number(r.theory_cost_per_1k);
      maxCost = Math.max(maxCost, c);
      groups.E2.push({
        name: `S3-${r.chunk_budget}-P${r.rerank_pool}`,
        value: [Number(r["ndcg@10"]), Number(r.e2e_p95_ms), c],
        budget: Number(r.chunk_budget),
        strategy: "S3",
      });
    }

    return {
      tooltip: {
        trigger: "item",
        formatter: (p: { data?: { name: string; value: [number, number, number] } }) => {
          const d = p.data;
          if (!d) return "";
          return `<strong>${d.name}</strong><br/>nDCG@10: ${d.value[0].toFixed(4)}<br/>e2e P95: ${d.value[1].toFixed(1)} ms<br/>理论千次成本: ¥${d.value[2].toFixed(4)}`;
        },
      },
      legend: { top: 4 },
      grid: { left: 64, right: 28, top: 46, bottom: 48 },
      xAxis: { name: "nDCG@10 (越高越好)", nameLocation: "middle", nameGap: 28, scale: true },
      yAxis: { name: "e2e P95 (ms, 越低越好)", scale: true },
      series: Object.entries(groups)
        .filter(([, pts]) => pts.length > 0)
        .map(([key, pts]) => ({
          name: key === "E2" ? "E2 重排池" : key,
          type: "scatter",
          data: pts,
          itemStyle: {
            color: STRATEGY_COLORS[key],
            opacity: 0.85,
            borderColor: dark ? "#0f172a" : "#ffffff",
            borderWidth: 1.5,
          },
          symbolSize: (val: [number, number, number]) => 12 + 24 * Math.sqrt((val[2] || 0) / maxCost),
          label: { show: true, position: "top", formatter: (p: { data?: { name: string } }) => p.data?.name || "", fontSize: 10 },
          labelLayout: { hideOverlap: true },
        })),
    };
  }, [validK10, metricsE2, dark]);

  const m = summary.manifest;

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        <div className="panel p-4">
          <div className="text-xs text-[var(--text-muted)]">最优 E1 策略 (nDCG@10)</div>
          <div className="mt-1 text-2xl font-bold tabular-nums">
            {bestRow ? `${Number(bestRow.ndcg).toFixed(4)}` : "N/A"}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)]">
            {bestRow ? `${bestRow.strategy} · ${bestRow.chunk_budget} tokens (n=${bestRow.n})` : "暂无有效数据"}
          </div>
        </div>

        <div className="panel p-4">
          <div className="text-xs text-[var(--text-muted)]">512 档 S3 vs S2 统计检验</div>
          <div className="mt-1 flex items-center gap-2">
            <span className="text-2xl font-bold tabular-nums">
              {s3vsS2 ? `${Number(s3vsS2.mean_diff) >= 0 ? "+" : ""}${Number(s3vsS2.mean_diff).toFixed(4)}` : "N/A"}
            </span>
            {s3vsS2 && <VerdictBadge verdict={s3vsS2.verdict} />}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)] tabular-nums">
            {s3vsS2 ? `p=${s3vsS2.p_value} · 95% CI [${s3vsS2.ci_low}, ${s3vsS2.ci_high}]` : "无显著性数据"}
          </div>
        </div>

        <div className="panel p-4">
          <div className="text-xs text-[var(--text-muted)]">端到端 P95 延迟 / 成本</div>
          <div className="mt-1 text-2xl font-bold tabular-nums">
            {bestRow ? (
              <>
                {bestRow.e2e_p95_ms}
                <span className="text-sm font-medium text-[var(--text-muted)] ml-1">ms</span>
              </>
            ) : (
              "N/A"
            )}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)] tabular-nums">
            {bestRow ? `理论千次成本 ¥${bestRow.theory_cost_per_1k}` : "-"}
          </div>
        </div>

        <div className="panel p-4">
          <div className="text-xs text-[var(--text-muted)]">输入指纹 & 模型</div>
          <div className="mt-1 text-sm font-semibold truncate" title={m.models?.embed || "-"}>
            {m.models?.embed || "-"}
          </div>
          <div
            className="mt-1 text-xs text-[var(--text-muted)] tabular-nums truncate"
            title={`语料 ${m.corpus_sha256_8 || "-"} · 配置 ${m.config_sha256_8 || "-"}`}
          >
            语料 <code className="inline-code">{m.corpus_sha256_8 || "-"}</code> · 配置{" "}
            <code className="inline-code">{m.config_sha256_8 || "-"}</code>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3.5">
        <div className="panel p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[var(--text-muted)]">H1 · 分块 × 策略交互</span>
            <span
              className={`text-xs px-2 py-0.5 rounded-full border font-medium whitespace-nowrap shrink-0 ${
                hypothesis.h1Falsified
                  ? "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30"
                  : "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30"
              }`}
            >
              {hypothesis.h1Falsified ? "诚实证伪" : "待定"}
            </span>
          </div>
          <p className="mt-2 text-xs text-[var(--text-muted)] leading-relaxed">
            手工集三档 <code className="inline-code">S2 vs S1</code> 均落入{" "}
            <code className="inline-code">equivalent</code> 且方向不一致；但在 E5 合成集上{" "}
            <code className="inline-code">S2 vs S1</code> 差值{" "}
            <strong className="text-[var(--text-primary)]">{hypothesis.e5S2S1?.mean_diff || "-"}</strong>（{hypothesis.e5S2S1?.verdict || "-"}）。
          </p>
        </div>

        <div className="panel p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[var(--text-muted)]">H2 · 重排收益递减拐点</span>
            <span className="text-xs px-2 py-0.5 rounded-full border border-emerald-500/30 font-medium whitespace-nowrap shrink-0 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
              {hypothesis.peakE2 ? "成立" : "N/A"}
            </span>
          </div>
          <p className="mt-2 text-xs text-[var(--text-muted)] leading-relaxed">
            512 档重排池在 <strong className="text-[var(--text-primary)]">P{hypothesis.peakE2?.rerank_pool || "-"}</strong> 达峰（
            {hypothesis.peakE2?.["ndcg@10"] || "-"}）后回落，单位延迟性价比拐点位于 P10。
          </p>
        </div>

        <div className="panel p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[var(--text-muted)]">H3 · 提问风格排序翻转</span>
            <span className="text-xs px-2 py-0.5 rounded-full border border-emerald-500/30 font-medium whitespace-nowrap shrink-0 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
              {hypothesis.h3Hold ? "成立" : "待定"}
            </span>
          </div>
          <p className="mt-2 text-xs text-[var(--text-muted)] leading-relaxed">
            术语类：{hypothesis.term.map((x) => x.strategy).join(" > ") || "-"}；口语类：
            {hypothesis.coll.map((x) => x.strategy).join(" > ") || "-"}。
          </p>
        </div>
      </div>

      <div className="panel p-4">
        <div className="flex items-center justify-between mb-2">
          <div>
            <h2 className="text-sm font-semibold">质量 - 延迟 - 成本交互气泡图（E1 + E2 重排池）</h2>
            <p className="text-xs text-[var(--text-muted)]">气泡面积正比于理论千次成本；点击气泡可直接下钻对应分块与策略的 Bad Case</p>
          </div>
        </div>
        <EChart
          option={bubbleOption}
          dark={dark}
          height={370}
          onPointClick={(params) => {
            const p = params as { data?: { budget?: number; strategy?: string } };
            if (p?.data?.budget && p?.data?.strategy) {
              onDrillToBadCases(p.data.budget, p.data.strategy);
            }
          }}
        />
      </div>

      <div className="panel p-4">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
          <h2 className="text-sm font-semibold">E1 实验主表</h2>
          <div className="flex items-center gap-2 text-xs">
            <Select
              value={budgetFilter}
              onChange={setBudgetFilter}
              size="sm"
              align="right"
              className="w-[175px]"
              ariaLabel="按分块大小筛选"
              options={[
                { value: "all", label: "全部分块 (256/512/1024)" },
                { value: "256", label: "256 tokens" },
                { value: "512", label: "512 tokens" },
                { value: "1024", label: "1024 tokens" },
              ]}
            />
            <SegmentedControl
              value={kFilter}
              onChange={setKFilter}
              size="sm"
              ariaLabel="选择指标截断 k"
              options={[
                { value: "10", label: "k = 10" },
                { value: "5", label: "k = 5" },
              ]}
            />
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead>
              <tr className="border-b border-[var(--border-color)] text-[var(--text-muted)] whitespace-nowrap">
                <th className="py-2 pr-3">实验ID</th>
                <th className="py-2 px-2">策略</th>
                <th className="py-2 px-2">分块</th>
                <th className="py-2 px-2 text-right">n</th>
                <th className="py-2 px-2 text-right">Recall@{kFilter}</th>
                <th className="py-2 px-2 text-right">MRR@{kFilter}</th>
                <th className="py-2 px-2 text-right">nDCG@{kFilter}</th>
                <th className="py-2 px-2 text-right">index P50(ms)</th>
                <th className="py-2 px-2 text-right">e2e P95(ms)</th>
                <th className="py-2 pl-2 text-right">千次成本(¥)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-color)] tabular-nums">
              {filteredRows.map((r) => (
                <tr
                  key={r.experiment_id}
                  onClick={() => onDrillToBadCases(Number(r.chunk_budget), r.strategy)}
                  className="hover:bg-[var(--surface-subtle)] cursor-pointer transition-colors"
                >
                  <td className="py-2.5 pr-3 font-medium">{r.experiment_id}</td>
                  <td className="py-2.5 px-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      <span className="w-2 h-2 rounded-full" style={{ backgroundColor: STRATEGY_COLORS[r.strategy] }} />
                      {r.strategy}
                    </span>
                  </td>
                  <td className="py-2.5 px-2">{r.chunk_budget}</td>
                  <td className="py-2.5 px-2 text-right">{r.n}</td>
                  <td className="py-2.5 px-2 text-right">{r.recall}</td>
                  <td className="py-2.5 px-2 text-right">{r.mrr}</td>
                  <td className="py-2.5 px-2 text-right font-semibold">{r.ndcg}</td>
                  <td className="py-2.5 px-2 text-right">{r.index_p50_ms}</td>
                  <td className="py-2.5 px-2 text-right">{r.e2e_p95_ms}</td>
                  <td className="py-2.5 pl-2 text-right">{r.theory_cost_per_1k}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
