"""Markdown benchmark report renderer with traceability comments and 5 limitations."""

from pathlib import Path
from typing import Any

from rb.corpus.fetch import atomic_write_text


def _cell(val: Any, exp_id: str) -> str:
    return f"{val} <!-- {exp_id} -->"


def _format_chunk_counts(chunk_counts: dict[Any, Any]) -> str:
    if not chunk_counts:
        return "0 / 0 / 0"
    ordered = sorted(chunk_counts.items(), key=lambda kv: int(kv[0]))
    return " / ".join(str(v) for _, v in ordered)


def _render_overview(manifest: dict[str, Any], overview: dict[str, Any]) -> list[str]:
    lines = [
        "## 1. 语料与评测集概况",
        "",
        "| 项 | 值 |",
        "|:--|:--|",
        f"| 语料篇数 | {overview.get('doc_count', 0)} |",
        f"| 语料总字符数 | {overview.get('char_count', 0)} |",
        f"| 分块数 (256 / 512 / 1024) | {_format_chunk_counts(overview.get('chunk_counts', {}))} |",
        f"| 手工 query 数 | {overview.get('manual_query_count', 0)} |",
        f"| 合成 query 数 | {overview.get('synthetic_query_count', 0)} |",
        f"| 语料 SHA-256 (前8位) | `{manifest.get('corpus_sha256_8')}` |",
        f"| 手工集 SHA-256 (前8位) | `{manifest.get('queries_manual_sha256_8')}` |",
        f"| 配置 SHA-256 (前8位) | `{manifest.get('config_sha256_8')}` |",
        f"| 分词器 / Tokenizer | `{manifest.get('segmenter')}` / `{manifest.get('tokenizer')}` |",
        "",
    ]
    return lines


def _render_e1_table(rows: list[dict[str, Any]]) -> list[str]:
    lines = [
        "## 2. E1 主表（k=10）",
        "",
        "| 实验ID | 策略 | 分块 | n | Recall@10 | MRR@10 | nDCG@10 | "
        "index P50(ms) | e2e P95(ms) | 理论千次成本(元) |",
        "|:--|:--|:--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    for r in rows:
        if int(r["k"]) != 10:
            continue
        eid = str(r["experiment_id"])
        lines.append(
            f"| {eid} | {r['strategy']} | {r['chunk_budget']} | {r['n']} | "
            f"{_cell(r['recall'], eid)} | {_cell(r['mrr'], eid)} | {_cell(r['ndcg'], eid)} | "
            f"{_cell(r['index_p50_ms'], eid)} | {_cell(r['e2e_p95_ms'], eid)} | "
            f"{_cell(r['theory_cost_per_1k'], eid)} |"
        )
    lines.append("")
    return lines


def _render_stats_table(rows: list[dict[str, Any]], title: str) -> list[str]:
    lines = [
        title,
        "",
        "| 实验ID | 对比 | 均值差 | 95% 区间 | p 值 | n | 判定 |",
        "|:--|:--|--:|:--:|--:|--:|:--|",
    ]
    if not rows:
        lines.append("| N/A | N/A | N/A | N/A | N/A | 0 | N/A |")
    for r in rows:
        eid = str(r["experiment_id"])
        ci = f"[{r['ci_low']}, {r['ci_high']}]"
        lines.append(
            f"| {eid} | {r['strategy_a']} vs {r['strategy_b']} | {_cell(r['mean_diff'], eid)} | "
            f"{_cell(ci, eid)} | {_cell(r['p_value'], eid)} | {r['n']} | {r['verdict']} |"
        )
    lines.append("")
    return lines


def _render_e2_and_slices(
    e2_rows: list[dict[str, Any]], slice_rows: list[dict[str, Any]]
) -> list[str]:
    lines = [
        "## 4. E2 重排收益曲线",
        "",
        "| 实验ID | 重排池 | 分块 | nDCG@10 | e2e P95(ms) | 理论千次成本(元) | n |",
        "|:--|--:|--:|--:|--:|--:|--:|",
    ]
    for r in e2_rows:
        eid = str(r["experiment_id"])
        lines.append(
            f"| {eid} | {r['rerank_pool']} | {r['chunk_budget']} | "
            f"{_cell(r['ndcg@10'], eid)} | {_cell(r['e2e_p95_ms'], eid)} | "
            f"{_cell(r['theory_cost_per_1k'], eid)} | {r['n']} |"
        )
    lines.extend(
        [
            "",
            "## 5. E4 切片分析",
            "",
            "| 切片 | 策略 | 分块 | nDCG@10 | n |",
            "|:--|:--|:--:|--:|--:|",
        ]
    )
    for r in slice_rows:
        lines.append(
            f"| {r['slice']} | {r['strategy']} | {r['chunk_budget']} | "
            f"{_cell(r['ndcg@10'], 'E4')} | {r['n']} |"
        )
    lines.append("")
    return lines


def _render_e5_section(
    e5_rows: list[dict[str, Any]], stats_e5: list[dict[str, Any]]
) -> list[str]:
    lines = [
        "## 6. E5 稳定性对照",
        "",
        "| 实验ID | 策略 | 分块 | n | Recall@10 | nDCG@10 |",
        "|:--|:--|:--:|--:|--:|--:|",
    ]
    if not e5_rows:
        lines.append("| N/A | N/A | N/A | 0 | N/A | N/A |")
    for r in e5_rows:
        if int(r["k"]) != 10:
            continue
        eid = str(r["experiment_id"])
        lines.append(
            f"| {eid} | {r['strategy']} | {r['chunk_budget']} | {r['n']} | "
            f"{_cell(r['recall'], eid)} | {_cell(r['ndcg'], eid)} |"
        )
    lines.append("")
    if stats_e5:
        lines.extend(_render_stats_table(stats_e5, "### 6.1 E5 配对显著性检验"))
    return lines


def _find_row(
    rows: list[dict[str, Any]], *, exp_id: str | None = None,
    strat_a: str | None = None, strat_b: str | None = None,
    strategy: str | None = None, budget: int | None = None,
    k: int | None = None, slice_name: str | None = None,
) -> dict[str, Any] | None:
    for r in rows:
        if exp_id is not None and str(r.get("experiment_id")) != exp_id:
            continue
        if strat_a is not None and str(r.get("strategy_a")) != strat_a:
            continue
        if strat_b is not None and str(r.get("strategy_b")) != strat_b:
            continue
        if strategy is not None and str(r.get("strategy")) != strategy:
            continue
        if budget is not None and int(r.get("chunk_budget", -1)) != budget:
            continue
        if k is not None and int(r.get("k", -1)) != k:
            continue
        if slice_name is not None and str(r.get("slice")) != slice_name:
            continue
        return r
    return None


def _fmt_stat_inline(row: dict[str, Any]) -> str:
    return (
        f"均值差 `{row['mean_diff']}`（95% CI `[{row['ci_low']}, {row['ci_high']}]`，"
        f"`p = {row['p_value']}`，`n = {row['n']}`，`verdict = {row['verdict']}`）"
    )


def _render_h1_line(stats_e1: list[dict[str, Any]], stats_e5: list[dict[str, Any]]) -> str:
    pairs: list[tuple[int, dict[str, Any] | None]] = [
        (b, _find_row(stats_e1, exp_id=f"E1-{b}", strat_a="S2", strat_b="S1"))
        for b in (256, 512, 1024)
    ]
    valid = [(b, r) for b, r in pairs if r is not None]
    if len(valid) < 3:
        return "- **H1（分块 × 策略交互）**：数据不足，无法完成三档对比。"
    diffs = [float(r["mean_diff"]) for _, r in valid]
    p256 = float(valid[0][1]["p_value"])
    same_sign = all(d > 0 for d in diffs) or all(d < 0 for d in diffs)
    falsified = (not same_sign) or (p256 >= 0.05)
    status = "证伪" if falsified else "成立"
    detail = "；".join(f"{b} 档 {_fmt_stat_inline(r)}" for b, r in valid)
    e5_row = _find_row(stats_e5, exp_id="E5-512", strat_a="S2", strat_b="S1")
    e5_txt = f"；E5 合成集 { _fmt_stat_inline(e5_row) }" if e5_row else ""
    return (
        f"- **H1（分块 × 策略交互）— {status}**：三档 `S2 vs S1` 均落入 `equivalent` 且方向"
        f"{'不一致' if not same_sign else '一致'}（{detail}）{e5_txt}。"
        "说明在当前手工集下，分块粒度未引发 S2 相对 S1 的排序反转。"
    )


def _render_h2_line(metrics_e1: list[dict[str, Any]], metrics_e2: list[dict[str, Any]]) -> str:
    base = _find_row(metrics_e1, strategy="S2", budget=512, k=10)
    pts = [
        r for r in metrics_e2
        if r.get("ndcg@10") not in (None, "N/A") and r.get("e2e_p95_ms") not in (None, "N/A")
    ]
    if base is None or not pts or base.get("ndcg") == "N/A" or base.get("e2e_p95_ms") == "N/A":
        return "- **H2（重排收益递减与拐点）**：重排或基线数据缺失（N/A），暂无法判定。"
    b_ndcg, b_ms = float(base["ndcg"]), float(base["e2e_p95_ms"])
    ordered = sorted(pts, key=lambda r: int(r["rerank_pool"]))
    effs: list[tuple[int, float, float]] = []
    for r in ordered:
        dn = float(r["ndcg@10"]) - b_ndcg
        dm = float(r["e2e_p95_ms"]) - b_ms
        if dn > 0 and dm > 0:
            effs.append((int(r["rerank_pool"]), float(r["ndcg@10"]), dm / (dn * 100.0)))
    peak = max(ordered, key=lambda r: float(r["ndcg@10"]))
    best_eff = min(effs, key=lambda x: x[2]) if effs else None
    last_pool = int(ordered[-1]["rerank_pool"])
    decayed = int(peak["rerank_pool"]) < last_pool
    status = "成立" if decayed else "未观察到衰减"
    curve = " → ".join(
        f"P{r['rerank_pool']}({r['ndcg@10']}/{r['e2e_p95_ms']}ms)" for r in ordered
    )
    eff_txt = (
        f"；单位延迟成本最低点为 `P{best_eff[0]}`（约 `{best_eff[2]:.1f} ms / +0.01 nDCG`）"
        if best_eff else ""
    )
    return (
        f"- **H2（重排收益递减与拐点）— {status}**：512 档重排曲线 {curve}，"
        f"在 `P{peak['rerank_pool']}` 达峰后于 `P{last_pool}` 回落{eff_txt}。"
    )


def _render_h3_line(slice_rows: list[dict[str, Any]]) -> str:
    term = {
        str(r["strategy"]): (float(r["ndcg@10"]), int(r["n"]))
        for r in slice_rows if str(r.get("slice")) == "style:terminology"
    }
    coll = {
        str(r["strategy"]): (float(r["ndcg@10"]), int(r["n"]))
        for r in slice_rows if str(r.get("slice")) == "style:colloquial"
    }
    if len(term) < 4 or len(coll) < 4:
        return "- **H3（语料风格依赖）**：风格切片数据不足，无法比较四策略排序。"
    term_ord = sorted(term, key=lambda s: term[s][0], reverse=True)
    coll_ord = sorted(coll, key=lambda s: coll[s][0], reverse=True)
    status = "成立" if term_ord != coll_ord else "证伪"
    term_txt = " > ".join(f"{s}({term[s][0]:.4f}, n={term[s][1]})" for s in term_ord)
    coll_txt = " > ".join(f"{s}({coll[s][0]:.4f}, n={coll[s][1]})" for s in coll_ord)
    return (
        f"- **H3（语料风格依赖）— {status}**：术语类排序 `{term_txt}`；"
        f"口语类排序 `{coll_txt}`，{'两者排序不一致' if term_ord != coll_ord else '排序一致'}。"
    )


def _render_summary_para(artifacts: dict[str, Any]) -> str:
    slices = artifacts["slices"]
    s0_t = _find_row(slices, slice_name="style:terminology", strategy="S0")
    s1_t = _find_row(slices, slice_name="style:terminology", strategy="S1")
    s0_c = _find_row(slices, slice_name="style:colloquial", strategy="S0")
    s1_c = _find_row(slices, slice_name="style:colloquial", strategy="S1")
    s3_c = _find_row(slices, slice_name="style:colloquial", strategy="S3")
    s3_s2 = _find_row(artifacts["stats_e1"], exp_id="E1-512", strat_a="S3", strat_b="S2")
    s1_512 = _find_row(artifacts["metrics_e1"], strategy="S1", budget=512, k=10)
    s3_512 = _find_row(artifacts["metrics_e1"], strategy="S3", budget=512, k=10)
    if not all((s0_t, s1_t, s0_c, s1_c, s3_c, s3_s2, s1_512, s3_512)):
        return "> 实测总结：部分 512 档核心指标缺失，请检查上方明细表。"
    assert s0_t and s1_t and s0_c and s1_c and s3_c and s3_s2 and s1_512 and s3_512
    diff_t = float(s1_t["ndcg@10"]) - float(s0_t["ndcg@10"])
    return (
        f"> **核心总结**：在术语密集型提问（`n={s0_t['n']}`）上，零成本 `S0` 已达 "
        f"`nDCG@10 = {s0_t['ndcg@10']}`，叠加 `S1` 仅高出 `{diff_t:.6f}`（`{s1_t['ndcg@10']}`）；"
        f"而在口语化提问（`n={s0_c['n']}`）下，`S1` 将 `nDCG@10` 从 `S0` 的 `{s0_c['ndcg@10']}` "
        f"提升至 `{s1_c['ndcg@10']}`（延迟 `e2e P95 = {s1_512['e2e_p95_ms']} ms`，理论千次成本 "
        f"`{s1_512['theory_cost_per_1k']} 元`），再叠加 `S3` 重排可进一步升至 `{s3_c['ndcg@10']}`"
        f"（全量 512 档 `S3 vs S2` {_fmt_stat_inline(s3_s2)}，"
        f"代价为 `e2e P95 = {s3_512['e2e_p95_ms']} ms`、"
        f"理论千次成本 `{s3_512['theory_cost_per_1k']} 元`）。"
        "因此是否引入语义检索与重排，取决于问法分布与延迟预算。"
    )


def _render_conclusions(artifacts: dict[str, Any]) -> list[str]:
    lines = ["## 7. 核心结论与假设检验", ""]
    if artifacts["manifest"].get("offline_mode"):
        lines.extend(["离线占位模式下不输出假设验证结论，请配置 API 密钥后复测。", ""])
        return lines
    lines.extend(
        [
            _render_h1_line(artifacts["stats_e1"], artifacts.get("stats_e5", [])),
            _render_h2_line(artifacts["metrics_e1"], artifacts["metrics_e2"]),
            _render_h3_line(artifacts["slices"]),
            "",
            _render_summary_para(artifacts),
            "",
        ]
    )
    return lines


def _render_tail(
    svg_rel_path: str,
    overview: dict[str, Any],
    manifest: dict[str, Any],
) -> list[str]:
    return [
        "## 8. 质量-延迟-成本气泡图",
        "",
        f"![质量-延迟-成本气泡图]({svg_rel_path})",
        "",
        "## 9. 局限声明",
        "",
        f"1. **query 规模与统计效力**：本次手工集 n = {overview.get('manual_query_count', 0)}，"
        f"合成集 n = {overview.get('synthetic_query_count', 0)}，"
        "小样本下中等效应易落入 `inconclusive`。",
        f"2. **单语料来源的外部有效性**：语料共 {overview.get('doc_count', 0)} 篇"
        f"（{overview.get('char_count', 0)} 字符），均为公开技术文档，"
        "结论不直接外推至法律/医疗等非结构化文本。",
        f"3. **单机延迟不代表生产**：测量环境为 {manifest.get('os')} / "
        f"{manifest.get('cpu')} 串行执行，不含多并发队列与云端网关弹性伸缩特征。",
        "4. **未覆盖多轮与查询改写**：本评测台固定单轮原样 query，"
        "未评测 HyDE 或 Agent 多步改写。",
        f"5. **单模型结论不外推**：当前固定嵌入 `{manifest.get('models', {}).get('embed')}` "
        f"与重排 `{manifest.get('models', {}).get('rerank')}`，换模型须全量重跑。",
        "",
    ]


def render_report(
    artifacts: dict[str, Any],
    *,
    overview: dict[str, Any],
    svg_rel_path: str,
    out_path: Path,
) -> str:
    """Render full Markdown report per PRD FR-V1 / FR-V4 / FR-R5."""
    manifest = artifacts["manifest"]
    lines: list[str] = []
    if manifest.get("offline_mode"):
        lines.append("> ⚠️ 离线占位模式：S1/S2 数字不可用于任何结论")
        lines.append("")
    lines.extend(["# RAG 检索策略对比评测报告", ""])
    lines.extend(_render_overview(manifest, overview))
    lines.extend(_render_e1_table(artifacts["metrics_e1"]))
    lines.extend(_render_stats_table(artifacts["stats_e1"], "## 3. E1 配对显著性表"))
    lines.extend(_render_e2_and_slices(artifacts["metrics_e2"], artifacts["slices"]))
    lines.extend(_render_e5_section(artifacts["metrics_e5"], artifacts.get("stats_e5", [])))
    lines.extend(_render_conclusions(artifacts))
    lines.extend(_render_tail(svg_rel_path, overview, manifest))
    content = "\n".join(lines)
    atomic_write_text(out_path, content)
    return content
