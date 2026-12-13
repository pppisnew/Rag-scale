"""Corpus cleaning and denoising rules per PRD FR-D2."""

import json
import re
from pathlib import Path
from typing import Any

from rb.corpus.fetch import atomic_write_text

_DIRECT_LINK_RE = re.compile(r'([^\[\]\n]*)\[\]\([^)\n]*"Direct link to [^"\n]*"\)')
_TRAILING_ANCHOR_RE = re.compile(
    r'\s*\[(?:¶|#|\u200b)?\]\([^)\n]*"'
    r'(?:Direct link to [^"\n]*|Permanent link|Link to this [^"\n]*|Permalink to [^"\n]*)"\)'
)
_ATX_HEADING_RE = re.compile(r"^#{1,6}\s+\S")
_ATX_LEVEL_RE = re.compile(r"^(#{1,6})\s+\S")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_FENCE_RE = re.compile(r"^\s*```")
_SETEXT_H1_RE = re.compile(r"^={3,}\s*$")
_SETEXT_H2_RE = re.compile(r"^-{3,}\s*$")
_SETEXT_SKIP_PREFIXES = ("#", "-", "*", "+", ">", "|", "`")
_NAV_EXACT_RE = re.compile(
    r"(Table of contents|Previous|Next|Edit this page|Was this page helpful|On this page)",
    re.IGNORECASE,
)


def _strip_anchors(text: str) -> str:
    cleaned = _DIRECT_LINK_RE.sub(r"\1", text)
    return _TRAILING_ANCHOR_RE.sub("", cleaned)


def _is_nav_noise_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if _NAV_EXACT_RE.search(stripped) and len(stripped) < 120:
        return True
    return False


def _keep_line(line: str, in_code_block: bool) -> bool:
    if in_code_block:
        return True
    stripped = line.strip()
    if not stripped:
        return True
    if _is_nav_noise_line(stripped):
        return False
    if _ATX_HEADING_RE.match(stripped):
        return True
    if len(stripped) < 15 and not _CJK_CHAR_RE.search(stripped):
        return False
    return True


def _normalize_setext_headings(text: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    in_code = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE_RE.match(line):
            in_code = not in_code
            out.append(line)
            i += 1
            continue
        if not in_code and i + 1 < len(lines):
            stripped = line.strip()
            prev_blank = i == 0 or not lines[i - 1].strip()
            nxt = lines[i + 1]
            if prev_blank and stripped and not stripped.startswith(_SETEXT_SKIP_PREFIXES):
                if _SETEXT_H1_RE.match(nxt):
                    out.append(f"# {stripped}")
                    i += 2
                    continue
                if _SETEXT_H2_RE.match(nxt):
                    out.append(f"## {stripped}")
                    i += 2
                    continue
        out.append(line)
        i += 1
    return "\n".join(out)


def count_top_level_sections(text: str) -> int:
    """Count top-level Markdown sections outside fenced code blocks."""
    levels: list[int] = []
    in_code = False
    for line in text.splitlines():
        if _FENCE_RE.match(line):
            in_code = not in_code
            continue
        if in_code:
            continue
        match = _ATX_LEVEL_RE.match(line.strip())
        if match:
            levels.append(len(match.group(1)))
    if not levels:
        return 0
    min_lvl = min(levels)
    top_count = sum(1 for lv in levels if lv == min_lvl)
    if top_count >= 2:
        return top_count
    if top_count == 1 and min_lvl == 1:
        next_lvl = min((lv for lv in levels if lv > 1), default=None)
        if next_lvl is not None:
            return sum(1 for lv in levels if lv == next_lvl)
    return top_count


def clean_markdown(text: str) -> tuple[str, dict[str, int]]:
    """Clean navigation noise and short orphan lines while preserving headings and code blocks."""
    before_chars = len(text)
    normalized = _normalize_setext_headings(text)
    step1 = _strip_anchors(normalized)
    in_code = False
    kept_lines: list[str] = []
    for raw_line in step1.splitlines():
        if _FENCE_RE.match(raw_line):
            in_code = not in_code
            kept_lines.append(raw_line)
            continue
        if _keep_line(raw_line, in_code):
            kept_lines.append(raw_line)

    collapsed: list[str] = []
    prev_blank = False
    for line in kept_lines:
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        collapsed.append(line)
        prev_blank = is_blank

    result = "\n".join(collapsed).strip() + "\n"
    fffd_count = result.count("\ufffd")
    return result, {
        "before_chars": before_chars,
        "after_chars": len(result),
        "fffd_count": fffd_count,
    }


def clean_corpus(
    corpus_path: Path,
    raw_dir: Path,
    report_path: Path,
) -> dict[str, Any]:
    """Clean all corpus documents, overwrite raw/*.md + corpus.json, write clean_report.json."""
    docs = json.loads(corpus_path.read_text(encoding="utf-8"))
    per_doc: list[dict[str, Any]] = []
    total_before = 0
    total_after = 0
    total_fffd = 0
    for doc in docs:
        cleaned, stats = clean_markdown(doc["text"])
        doc["text"] = cleaned
        doc["char_count"] = len(cleaned)
        atomic_write_text(raw_dir / f"{doc['doc_id']}.md", cleaned)
        before = stats["before_chars"]
        after = stats["after_chars"]
        reduction = round(((before - after) / before) * 100, 2) if before else 0.0
        total_before += before
        total_after += after
        total_fffd += stats["fffd_count"]
        per_doc.append(
            {
                "doc_id": doc["doc_id"],
                "before_chars": before,
                "after_chars": after,
                "reduction_pct": reduction,
                "fffd_count": stats["fffd_count"],
                "direct_link_count": cleaned.count("Direct link to"),
                "top_level_sections": count_top_level_sections(cleaned),
            }
        )

    atomic_write_text(corpus_path, json.dumps(docs, ensure_ascii=False, indent=2) + "\n")
    fffd_ratio = (total_fffd / total_after) if total_after else 0.0
    report = {
        "formula": "fffd_ratio = total_fffd_count / total_after_chars",
        "total_docs": len(docs),
        "total_before_chars": total_before,
        "total_after_chars": total_after,
        "total_reduction_pct": round(((total_before - total_after) / total_before) * 100, 2)
        if total_before
        else 0.0,
        "total_fffd_count": total_fffd,
        "fffd_ratio": fffd_ratio,
        "docs": per_doc,
    }
    atomic_write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report
