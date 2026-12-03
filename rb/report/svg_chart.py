"""Pure-Python SVG bubble scatter plot (X=nDCG@10, Y=e2e_p95_ms, area=cost)."""

import math
from html import escape
from pathlib import Path
from typing import Any

from rb.corpus.fetch import atomic_write_text

_COLORS = {"S0": "#64748b", "S1": "#2563eb", "S2": "#16a34a", "S3": "#dc2626"}


def _extract_points(metrics_e1: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
    return points


def _scale(val: float, vmin: float, vmax: float, px_min: float, px_max: float) -> float:
    if vmax <= vmin:
        return (px_min + px_max) / 2.0
    ratio = (val - vmin) / (vmax - vmin)
    return px_min + ratio * (px_max - px_min)


def render_bubble_svg(metrics_e1: list[dict[str, Any]], out_path: Path) -> str:
    """Render SVG bubble scatter plot without any Pareto frontier line."""
    points = _extract_points(metrics_e1)
    w, h = 820, 480
    pad_l, pad_r, pad_t, pad_b = 80, 40, 50, 70
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="410" y="28" text-anchor="middle" font-size="16" font-family="sans-serif" '
        'font-weight="bold" fill="#0f172a">Quality vs Latency vs Cost</text>',
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{pad_l + plot_w}" y2="{pad_t + plot_h}" '
        'stroke="#334155" stroke-width="1.5"/>',
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t + plot_h}" '
        'stroke="#334155" stroke-width="1.5"/>',
        f'<text x="{pad_l + plot_w / 2}" y="{h - 18}" text-anchor="middle" font-size="13" '
        'font-family="sans-serif" fill="#334155">nDCG@10 (Higher is Better)</text>',
        f'<text x="22" y="{pad_t + plot_h / 2}" text-anchor="middle" font-size="13" '
        f'font-family="sans-serif" fill="#334155" transform="rotate(-90 22 {pad_t + plot_h / 2})">'
        'e2e P95 Latency (ms, Lower is Better)</text>',
    ]
    if points:
        xs = [p["x"] for p in points]
        ys = [p["y"] for p in points]
        max_c = max((p["cost"] for p in points), default=0.0)
        xmin, xmax = max(0.0, min(xs) - 0.05), min(1.0, max(xs) + 0.05)
        ymin, ymax = 0.0, max(max(ys) * 1.15, 1.0)
        for p in points:
            cx = _scale(p["x"], xmin, xmax, pad_l + 20, pad_l + plot_w - 20)
            cy = _scale(p["y"], ymin, ymax, pad_t + plot_h - 15, pad_t + 15)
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
    lines.append("</svg>")
    svg = "\n".join(lines) + "\n"
    atomic_write_text(out_path, svg)
    return svg
