"""Heading-aware markdown chunker with sentence accumulation and overlap control."""

import json
import math
import re
from pathlib import Path
from typing import Any

from rb.clients.cache import normalize_text
from rb.corpus.fetch import atomic_write_text

try:
    import tiktoken as _tiktoken

    _ENCODING = _tiktoken.get_encoding("cl100k_base")
except ImportError:  # pragma: no cover - optional fallback
    _tiktoken = None
    _ENCODING = None

_ATX_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*```")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？\n])\s*|(?<=[.!?])(?:\s+|$)")


def active_tokenizer_name() -> str:
    """Return active token counter implementation name for manifest logging."""
    return "tiktoken:cl100k_base" if _ENCODING is not None else "fallback:char_estimate"


def count_tokens(text: str) -> int:
    """Count tokens using tiktoken cl100k_base or deterministic fallback heuristic."""
    if not text:
        return 0
    if _ENCODING is not None:
        return len(_ENCODING.encode(text, disallowed_special=()))
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, cjk + math.ceil(other / 4))


def _split_sections(text: str) -> list[tuple[str, str]]:
    stack: list[tuple[int, str]] = []
    sections: list[tuple[str, str]] = []
    buf: list[str] = []
    in_code = False

    def flush() -> None:
        content = "\n".join(buf).strip()
        if content:
            path = " > ".join(title for _, title in stack)
            sections.append((path, content))

    for line in text.splitlines():
        if _FENCE_RE.match(line):
            in_code = not in_code
            buf.append(line)
            continue
        match = None if in_code else _ATX_RE.match(line)
        if match:
            flush()
            buf.clear()
            level = len(match.group(1))
            title = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            buf.append(line)
        else:
            buf.append(line)
    flush()
    return sections


def _hard_split_piece(text: str, budget: int) -> list[str]:
    pieces: list[str] = []
    remaining = text.strip()
    while remaining:
        if count_tokens(remaining) <= budget:
            pieces.append(remaining)
            break
        lo, hi = 1, len(remaining)
        best = 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if count_tokens(remaining[:mid]) <= budget:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        cut = remaining[:best].rstrip() or remaining[:1]
        pieces.append(cut)
        remaining = remaining[len(cut) :].lstrip()
    return pieces


def _split_sentences(section_text: str, budget: int) -> list[str]:
    raw_units = [u.strip() for u in _SENTENCE_SPLIT_RE.split(section_text) if u.strip()]
    units: list[str] = []
    for unit in raw_units:
        if count_tokens(unit) <= budget:
            units.append(unit)
        else:
            units.extend(_hard_split_piece(unit, budget))
    return units


def _chunk_section(title_path: str, text: str, budget: int, overlap_tokens: int) -> list[str]:
    units = _split_sentences(text, budget)
    if not units:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(units):
        end = start
        cur_parts: list[str] = []
        while end < len(units):
            candidate = "\n".join(cur_parts + [units[end]]) if cur_parts else units[end]
            if count_tokens(candidate) <= budget:
                cur_parts.append(units[end])
                end += 1
            else:
                break
        if end == start:
            cur_parts.append(units[start])
            end = start + 1
        chunks.append("\n".join(cur_parts))
        if end >= len(units):
            break
        if overlap_tokens <= 0:
            start = end
            continue
        ov_start = end
        ov_toks = 0
        while ov_start - 1 > start:
            next_toks = ov_toks + count_tokens(units[ov_start - 1])
            if next_toks > overlap_tokens:
                break
            ov_start -= 1
            ov_toks = next_toks
        start = max(start + 1, ov_start)
    return chunks


def chunk_document(
    doc: dict[str, Any],
    budget: int,
    overlap_ratio: float,
    min_tokens: int,
) -> list[dict[str, Any]]:
    """Chunk one document into token-bounded chunks with unique sequential chunk_ids."""
    overlap_tokens = int(budget * overlap_ratio)
    raw_chunks: list[tuple[str, str]] = []
    for title_path, sec_text in _split_sections(doc["text"]):
        for piece in _chunk_section(title_path, sec_text, budget, overlap_tokens):
            raw_chunks.append((title_path, piece))

    merged: list[tuple[str, str]] = []
    idx = 0
    while idx < len(raw_chunks):
        tp, txt = raw_chunks[idx]
        if count_tokens(txt) < min_tokens and idx + 1 < len(raw_chunks):
            next_tp, next_txt = raw_chunks[idx + 1]
            combined = f"{txt}\n{next_txt}"
            if count_tokens(combined) <= budget:
                raw_chunks[idx + 1] = (next_tp or tp, combined)
                idx += 1
                continue
        if count_tokens(txt) >= min_tokens:
            merged.append((tp, txt))
        idx += 1

    seen_norm: set[str] = set()
    final_chunks: list[dict[str, Any]] = []
    for tp, txt in merged:
        norm = normalize_text(txt)
        if not norm or norm in seen_norm:
            continue
        seen_norm.add(norm)
        seq = len(final_chunks)
        final_chunks.append(
            {
                "chunk_id": f"{doc['doc_id']}#{seq:04d}",
                "doc_id": doc["doc_id"],
                "title_path": tp,
                "n_tokens": count_tokens(txt),
                "text": txt,
            }
        )
    return final_chunks


def build_chunks(
    corpus_path: Path,
    out_path: Path,
    budget: int,
    overlap_ratio: float,
    min_tokens: int,
) -> list[dict[str, Any]]:
    """Chunk all documents in corpus.json for a single budget and write chunks_<budget>.json."""
    docs = json.loads(corpus_path.read_text(encoding="utf-8"))
    all_chunks: list[dict[str, Any]] = []
    for doc in docs:
        all_chunks.extend(chunk_document(doc, budget, overlap_ratio, min_tokens))
    atomic_write_text(out_path, json.dumps(all_chunks, ensure_ascii=False, indent=2) + "\n")
    return all_chunks
