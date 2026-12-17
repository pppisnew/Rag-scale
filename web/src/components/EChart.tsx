import { useEffect, useRef } from "react";
import * as echarts from "echarts";

interface EChartProps {
  option: echarts.EChartsCoreOption;
  dark: boolean;
  height?: number;
  onPointClick?: (params: unknown) => void;
}

export function EChart({ option, dark, height = 360, onPointClick }: EChartProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    const instance = echarts.init(el, dark ? "dark" : undefined);
    chartRef.current = instance;
    const obs = new ResizeObserver(() => instance.resize());
    obs.observe(el);
    return () => {
      obs.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
  }, [dark]);

  useEffect(() => {
    const inst = chartRef.current;
    if (!inst) return;
    inst.setOption({ backgroundColor: "transparent", ...option }, true);
  }, [option, dark]);

  useEffect(() => {
    const inst = chartRef.current;
    if (!inst || !onPointClick) return;
    inst.off("click");
    inst.on("click", onPointClick);
    return () => {
      inst.off("click");
    };
  }, [onPointClick, dark]);

  return <div ref={hostRef} style={{ width: "100%", height }} />;
}
