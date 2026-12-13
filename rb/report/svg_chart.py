"""Pure-Python SVG bubble scatter plot (X=nDCG@10, Y=e2e_p95_ms, area=cost)."""

import math
from html import escape
from pathlib import Path
from typing import Any

from rb.corpus.fetch import atomic_write_text

_COLORS = {
    "S0": "#64748b",
    "S1": "#2563eb",
    "S2": "#16a34a",
    "S3": "#dc2626",
    "E2": "#9333ea",
}


def _extract_points(
    metrics_e1: list[dict[str, Any]],
    metrics_e2: list[dict[str, Any]] | None = None,
    default_rerank_pool: int = 20,
) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for row in metrics_e1:
        if int(row["k"]) != 10:
            continue
        if row["ndcg"] == "N/A" or row["e2e_p95_ms"] == "N/A":
            continue
        cost = 0.0 if row["theory_cost_per_1k"] == "N/A" else float(row["theory_cost_per_1k"])
        points.append(
            {
                "label": f"{row['strategy']}-{row['chunk_budget']}",
                "strategy": str(row["strategy"]),
                "x": float(row["ndcg"]),
                "y": float(row["e2e_p95_ms"]),
                "cost": cost,
            }
        )
    if metrics_e2:
        has_s3 = any(p["strategy"] == "S3" for p in points)
        for row in metrics_e2:
            if row.get("ndcg@10") in (None, "N/A") or row.get("e2e_p95_ms") in (None, "N/A"):
                continue
            pool = int(row["rerank_pool"])
            if has_s3 and pool == default_rerank_pool:
                continue
            cost = (
                0.0
                if row.get("theory_cost_per_1k") in (None, "N/A")
                else float(row["theory_cost_per_1k"])
            )
            points.append(
                {
                    "label": f"S3-{row['chunk_budget']}-P{pool}",
                    "strategy": "E2",
                    "x": float(row["ndcg@10"]),
                    "y": float(row["e2e_p95_ms"]),
                    "cost": cost,
                }
            )
    return points


def _scale(val: float, vmin: float, vmax: float, px_min: float, px_max: float) -> float:
    if vmax <= vmin:
        return (px_min + px_max) / 2.0
    ratio = (val - vmin) / (vmax - vmin)
    return px_min + ratio * (px_max - px_min)


def _legend_lines(w: int, h: int) -> list[str]:
    items = [("S0", "S0 BM25"), ("S1", "S1 Dense"), ("S2", "S2 RRF"),
             ("S3", "S3 Rerank"), ("E2", "E2 Rerank Pool")]
    out: list[str] = []
    start_x = max(80, (w - len(items) * 120) // 2)
    for idx, (key, title) in enumerate(items):
        lx = start_x + idx * 125
        ly = h - 42
        out.append(f'<circle cx="{lx}" cy="{ly}" r="5" fill="{_COLORS[key]}" fill-opacity="0.75"/>')
        out.append(
            f'<text x="{lx + 10}" y="{ly + 4}" font-size="11" font-family="sans-serif" '
            f'fill="#334155">{escape(title)}</text>'
        )
    return out


def render_bubble_svg(
    metrics_e1: list[dict[str, Any]],
    out_path: Path,
    *,
    metrics_e2: list[dict[str, Any]] | None = None,
    default_rerank_pool: int = 20,
) -> str:
    """Render SVG bubble scatter plot (E1 + optional E2 pools) without any Pareto line."""
    points = _extract_points(metrics_e1, metrics_e2, default_rerank_pool=default_rerank_pool)
    w, h = 840, 510
    pad_l, pad_r, pad_t, pad_b = 80, 45, 50, 95
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="420" y="28" text-anchor="middle" font-size="16" font-family="sans-serif" '
        'font-weight="bold" fill="#0f172a">Quality vs Latency vs Cost</text>',
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{pad_l + plot_w}" y2="{pad_t + plot_h}" '
        'stroke="#334155" stroke-width="1.5"/>',
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t + plot_h}" '
        'stroke="#334155" stroke-width="1.5"/>',
        f'<text x="{pad_l + plot_w / 2}" y="{h - 14}" text-anchor="middle" font-size="13" '
        'font-family="sans-serif" fill="#334155">nDCG@10 (Higher is Better)</text>',
        f'<text x="22" y="{pad_t + plot_h / 2}" text-anchor="middle" font-size="13" '
        f'font-family="sans-serif" fill="#334155" transform="rotate(-90 22 {pad_t + plot_h / 2})">'
        'e2e P95 Latency (ms, Lower is Better)</text>',
    ]
    if points:
        xs, ys = [p["x"] for p in points], [p["y"] for p in points]
        max_c = max((p["cost"] for p in points), default=0.0)
        xmin, xmax = max(0.0, min(xs) - 0.05), min(1.0, max(xs) + 0.05)
        ymin, ymax = 0.0, max(max(ys) * 1.15, 1.0)
        for p in points:
            cx = _scale(p["x"], xmin, xmax, pad_l + 24, pad_l + plot_w - 24)
            cy = _scale(p["y"], ymin, ymax, pad_t + plot_h - 16, pad_t + 16)
            r = 7.0 + (18.0 * math.sqrt(p["cost"] / max_c) if max_c > 0 else 0.0)
            color = _COLORS.get(p["strategy"], "#0ea5e9")
            lbl = escape(p["label"])
            lines.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{color}" '
                'fill-opacity="0.65" stroke="#0f172a" stroke-width="1"/>'
            )
            lines.append(
                f'<text x="{cx:.1f}" y="{cy - r - 4:.1f}" text-anchor="middle" '
                f'font-size="11" font-family="sans-serif" fill="#1e293b">{lbl}</text>'
            )
    lines.extend(_legend_lines(w, h))
    lines.append("</svg>")
    svg = "\n".join(lines) + "\n"
    atomic_write_text(out_path, svg)
    return svg
