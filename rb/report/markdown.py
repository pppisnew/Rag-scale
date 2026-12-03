"""Markdown benchmark report renderer with traceability comments and 5 limitations."""

from pathlib import Path
from typing import Any

from rb.corpus.fetch import atomic_write_text


def _cell(val: Any, exp_id: str) -> str:
    return f"{val} <!-- {exp_id} -->"


def _render_overview(manifest: dict[str, Any], overview: dict[str, Any]) -> list[str]:
    lines = [
        "## 1. 语料与评测集概况",
        "",
        "| 项 | 值 |",
        "|:--|:--|",
        f"| 语料篇数 | {overview.get('doc_count', 0)} |",
        f"| 语料总字符数 | {overview.get('char_count', 0)} |",
        f"| 分块数 (256 / 512 / 1024) | {overview.get('chunk_counts', {})} |",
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


def _render_e5_and_tail(
    e5_rows: list[dict[str, Any]],
    svg_rel_path: str,
    overview: dict[str, Any],
    manifest: dict[str, Any],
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
    lines.extend(
        [
            "",
            "## 7. 质量-延迟-成本气泡图",
            "",
            f"![质量-延迟-成本气泡图]({svg_rel_path})",
            "",
            "## 8. 局限声明",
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
    )
    return lines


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
    lines.extend(_render_e5_and_tail(artifacts["metrics_e5"], svg_rel_path, overview, manifest))
    content = "\n".join(lines)
    atomic_write_text(out_path, content)
    return content
