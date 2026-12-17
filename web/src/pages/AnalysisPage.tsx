import { useMemo, useState } from "react";
import type { EChartsCoreOption } from "echarts";
import { EChart } from "../components/EChart";
import { STRATEGY_COLORS, VerdictBadge } from "../components/Badges";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import type { E2Row, MetricRow, SliceRow, StatRow } from "../lib/types";

interface AnalysisPageProps {
  statsE1: StatRow[];
  statsE5: StatRow[];
  metricsE2: E2Row[];
  metricsE5: MetricRow[];
  slices: SliceRow[];
  dark: boolean;
}

export function AnalysisPage({
  statsE1,
  statsE5,
  metricsE2,
  metricsE5,
  slices,
  dark,
}: AnalysisPageProps) {
  const [sliceDim, setSliceDim] = useState<"style" | "category" | "lang">("style");

  const bootstrapOption: EChartsCoreOption = useMemo(() => {
    const allStats = [...statsE1, ...statsE5];
    const labels = allStats.map((r) => `${r.experiment_id}\n${r.strategy_a}-${r.strategy_b}`);
    const means = allStats.map((r) => Number(r.mean_diff));
    const lows = allStats.map((r) => Number(r.ci_low));
    const highs = allStats.map((r) => Number(r.ci_high));
    const errData = allStats.map((_, idx) => [idx, lows[idx], highs[idx], means[idx]]);

    return {
      tooltip: {
        trigger: "axis",
        formatter: (params: Array<{ dataIndex: number }>) => {
          const i = params[0]?.dataIndex ?? 0;
          const r = allStats[i];
          if (!r) return "";
          return `<strong>${r.experiment_id} · ${r.strategy_a} vs ${r.strategy_b}</strong><br/>均值差: ${r.mean_diff}<br/>95% CI: [${r.ci_low}, ${r.ci_high}]<br/>p = ${r.p_value}, n = ${r.n} (${r.verdict})`;
        },
      },
      grid: { left: 56, right: 24, top: 36, bottom: 72 },
      xAxis: { type: "category", data: labels, axisLabel: { interval: 0, fontSize: 10, rotate: 20 } },
      yAxis: { name: "ΔnDCG@10 (95% CI)", splitLine: { lineStyle: { type: "dashed" } } },
      series: [
        {
          name: "均值差",
          type: "scatter",
          data: means,
          symbolSize: 9,
          itemStyle: {
            color: (p: { dataIndex: number }) =>
              allStats[p.dataIndex]?.verdict === "significant" ? "#10b981" : "#2563eb",
          },
          markLine: {
            silent: true,
            symbol: "none",
            data: [
              { yAxis: 0, lineStyle: { color: "#64748b", width: 1.5 } },
              { yAxis: 0.03, lineStyle: { color: "#f59e0b", type: "dashed" } },
              { yAxis: -0.03, lineStyle: { color: "#f59e0b", type: "dashed" } },
            ],
          },
        },
        {
          name: "95% CI",
          type: "custom",
          renderItem: (
            _params: unknown,
            api: { value: (i: number) => number; coord: (v: [number, number]) => [number, number] }
          ) => {
            const idx = api.value(0);
            const lo = api.coord([idx, api.value(1)]);
            const hi = api.coord([idx, api.value(2)]);
            return {
              type: "line",
              shape: { x1: lo[0], y1: lo[1], x2: hi[0], y2: hi[1] },
              style: { stroke: dark ? "#cbd5e1" : "#334155", lineWidth: 2 },
            };
          },
          data: errData,
        },
      ],
    };
  }, [statsE1, statsE5, dark]);

  const e2Option: EChartsCoreOption = useMemo(() => {
    const valid = metricsE2.filter((r) => r["ndcg@10"] !== "N/A");
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 4 },
      grid: { left: 56, right: 64, top: 42, bottom: 40 },
      xAxis: { type: "category", data: valid.map((r) => `P${r.rerank_pool}`) },
      yAxis: [
        { type: "value", name: "nDCG@10", min: (v: { min: number }) => Math.max(0, Number((v.min - 0.02).toFixed(2))) },
        { type: "value", name: "e2e P95 (ms)" },
      ],
      series: [
        { name: "nDCG@10", type: "line", yAxisIndex: 0, data: valid.map((r) => Number(r["ndcg@10"])), smooth: true, itemStyle: { color: "#e11d48" } },
        { name: "e2e P95 (ms)", type: "bar", yAxisIndex: 1, data: valid.map((r) => Number(r.e2e_p95_ms)), itemStyle: { color: "#8b5cf6", opacity: 0.45 } },
      ],
    };
  }, [metricsE2]);

  const sliceOption: EChartsCoreOption = useMemo(() => {
    const filtered = slices.filter((r) => r.slice.startsWith(`${sliceDim}:`));
    const cats = Array.from(new Set(filtered.map((r) => r.slice.replace(`${sliceDim}:`, ""))));
    const strats = ["S0", "S1", "S2", "S3"].filter((s) => filtered.some((r) => r.strategy === s));
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 4 },
      grid: { left: 50, right: 20, top: 40, bottom: 40 },
      xAxis: { type: "category", data: cats },
      yAxis: { type: "value", name: "nDCG@10", max: 1 },
      series: strats.map((s) => ({
        name: s,
        type: "bar",
        itemStyle: { color: STRATEGY_COLORS[s] },
        data: cats.map((c) => {
          const hit = filtered.find((r) => r.strategy === s && r.slice === `${sliceDim}:${c}`);
          return hit ? Number(hit["ndcg@10"]) : 0;
        }),
      })),
    };
  }, [slices, sliceDim]);

  return (
    <div className="space-y-5">
      <div className="panel p-4">
        <h2 className="text-sm font-semibold mb-1">配对 Bootstrap 显著性森林图（E1 + E5）</h2>
        <p className="text-xs text-[var(--text-muted)] mb-2">虚线为 ±0.03 业务等价阈值带；绿色圆点表示统计显著且跨越 ±0.03</p>
        <EChart option={bootstrapOption} dark={dark} height={330} />
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead>
              <tr className="border-b border-[var(--border-color)] text-[var(--text-muted)]">
                <th className="py-1.5 pr-3">实验ID</th>
                <th className="py-1.5 px-2">对比</th>
                <th className="py-1.5 px-2 text-right">均值差</th>
                <th className="py-1.5 px-2 text-right">95% 区间</th>
                <th className="py-1.5 px-2 text-right">p 值</th>
                <th className="py-1.5 px-2 text-right">n</th>
                <th className="py-1.5 pl-2">判定</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-color)] tabular-nums">
              {[...statsE1, ...statsE5].map((r, i) => (
                <tr key={`${r.experiment_id}-${r.strategy_a}-${i}`} className="hover:bg-[var(--surface-subtle)]/70 transition-colors">
                  <td className="py-1.5 pr-3 font-medium">{r.experiment_id}</td>
                  <td className="py-1.5 px-2">{r.strategy_a} vs {r.strategy_b}</td>
                  <td className="py-1.5 px-2 text-right font-semibold">{r.mean_diff}</td>
                  <td className="py-1.5 px-2 text-right">[{r.ci_low}, {r.ci_high}]</td>
                  <td className="py-1.5 px-2 text-right">{r.p_value}</td>
                  <td className="py-1.5 px-2 text-right">{r.n}</td>
                  <td className="py-1.5 pl-2"><VerdictBadge verdict={r.verdict} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="panel p-4">
          <h2 className="text-sm font-semibold mb-2">E2 重排池双轴收益-延迟曲线</h2>
          <EChart option={e2Option} dark={dark} height={310} />
        </div>

        <div className="panel p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
            <h2 className="text-sm font-semibold">E4 切片策略对比（512 档）</h2>
            <SegmentedControl
              value={sliceDim}
              onChange={setSliceDim}
              size="xs"
              ariaLabel="选择切片维度"
              options={[
                { value: "style", label: "提问风格" },
                { value: "category", label: "类别" },
                { value: "lang", label: "语言" },
              ]}
            />
          </div>
          <EChart option={sliceOption} dark={dark} height={310} />
        </div>
      </div>

      {metricsE5.length > 0 && (
        <div className="panel p-4">
          <h2 className="text-sm font-semibold mb-2">E5 合成评测集稳定性明细（k=10）</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead>
                <tr className="border-b border-[var(--border-color)] text-[var(--text-muted)]">
                  <th className="py-1.5 pr-3">实验ID</th>
                  <th className="py-1.5 px-2">策略</th>
                  <th className="py-1.5 px-2 text-right">n</th>
                  <th className="py-1.5 px-2 text-right">Recall@10</th>
                  <th className="py-1.5 px-2 text-right">MRR@10</th>
                  <th className="py-1.5 pl-2 text-right">nDCG@10</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-color)]">
                {metricsE5.filter((r) => r.k === "10").map((r) => (
                  <tr key={r.experiment_id} className="hover:bg-[var(--surface-subtle)]/70 transition-colors">
                    <td className="py-1.5 pr-3 font-medium">{r.experiment_id}</td>
                    <td className="py-1.5 px-2">
                      <span className="inline-flex items-center gap-1.5 font-semibold">
                        <span className="w-2 h-2 rounded-full" style={{ backgroundColor: STRATEGY_COLORS[r.strategy] }} />
                        {r.strategy}
                      </span>
                    </td>
                    <td className="py-1.5 px-2 text-right">{r.n}</td>
                    <td className="py-1.5 px-2 text-right">{r.recall}</td>
                    <td className="py-1.5 px-2 text-right">{r.mrr}</td>
                    <td className="py-1.5 pl-2 text-right font-semibold">{r.ndcg}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
