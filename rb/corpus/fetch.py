"""Fetch public technical documentation via r.jina.ai into structured corpus files."""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from rb.clients.http import get_text
from rb.config import RetryConfig

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def slugify_doc_id(url: str) -> str:
    """Derive a slug doc_id from the last non-empty segment of a URL path."""
    parsed = urlparse(url.strip())
    parts = [p for p in parsed.path.split("/") if p]
    raw = parts[-1] if parts else parsed.netloc
    slug = _NON_ALNUM_RE.sub("-", raw.lower()).strip("-")
    return slug or "doc"


def _make_unique_doc_id(url: str, seen: set[str]) -> str:
    base = slugify_doc_id(url)
    candidate = base
    if candidate in seen:
        parts = [p for p in urlparse(url.strip()).path.split("/") if p]
        if len(parts) >= 2:
            prefix = _NON_ALNUM_RE.sub("-", parts[-2].lower()).strip("-")
            candidate = f"{prefix}-{base}" if prefix else base
    idx = 2
    while candidate in seen:
        candidate = f"{base}-{idx}"
        idx += 1
    seen.add(candidate)
    return candidate


def _extract_jina_body(raw_text: str, fallback_title: str) -> tuple[str, str]:
    title = fallback_title
    body = raw_text
    for line in raw_text.splitlines()[:10]:
        if line.startswith("Title:"):
            title = line.split(":", 1)[1].strip() or fallback_title
            break
    marker = "Markdown Content:"
    if marker in raw_text:
        body = raw_text.split(marker, 1)[1].lstrip("\r\n")
    return title, body


def _detect_lang(url: str, text: str) -> str:
    if "/zh" in url.lower():
        return "zh"
    cjk_count = len(_CJK_RE.findall(text[:4000]))
    return "zh" if cjk_count >= 40 else "en"


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write text file via temporary file and os.replace."""
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def fetch_sources(
    sources_path: Path,
    raw_dir: Path,
    corpus_path: Path,
    timeout_s: float,
    retry_cfg: RetryConfig,
    *,
    max_docs: int = 60,
    max_chars: int = 400_000,
) -> list[dict[str, Any]]:
    """Fetch source URLs via r.jina.ai and write raw markdown plus corpus.json."""
    urls = [
        line.strip()
        for line in sources_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ][:max_docs]
    raw_dir.mkdir(parents=True, exist_ok=True)
    seen_ids: set[str] = set()
    docs: list[dict[str, Any]] = []
    total_chars = 0
    for url in urls:
        doc_id = _make_unique_doc_id(url, seen_ids)
        raw_resp = get_text(f"https://r.jina.ai/{url}", timeout_s, retry_cfg)
        title, body = _extract_jina_body(raw_resp, doc_id)
        if total_chars + len(body) > max_chars and docs:
            break
        total_chars += len(body)
        fetched_at = datetime.now().astimezone().isoformat(timespec="seconds")
        atomic_write_text(raw_dir / f"{doc_id}.md", body)
        docs.append(
            {
                "doc_id": doc_id,
                "title": title,
                "url": url,
                "lang": _detect_lang(url, body),
                "char_count": len(body),
                "fetched_at": fetched_at,
                "text": body,
            }
        )
    atomic_write_text(corpus_path, json.dumps(docs, ensure_ascii=False, indent=2) + "\n")
    return docs
