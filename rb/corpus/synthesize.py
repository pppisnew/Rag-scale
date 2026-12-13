"""Synthetic colloquial query generation via DeepSeek with strict FR-D5 filtering."""

import json
import random
import re
from pathlib import Path
from typing import Any

from rb.clients.cache import normalize_text
from rb.clients.deepseek import DeepSeekClient
from rb.corpus.fetch import atomic_write_text
from rb.corpus.validate import longest_common_substring_len

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_WORD_RE = re.compile(r"[a-z0-9_]+")
_VALID_SYNTH_CATS = frozenset({"concept", "api_usage", "configuration", "troubleshooting"})


def _is_substantive_chunk(chunk: dict[str, Any]) -> bool:
    if int(chunk.get("n_tokens", 0)) < 120:
        return False
    lines = [ln.strip() for ln in str(chunk.get("text", "")).splitlines() if ln.strip()]
    prose = [ln for ln in lines if not ln.startswith("#") and not ln.startswith("```")]
    return len(" ".join(prose)) >= 120


def select_synthesis_chunks(
    chunks_512: list[dict[str, Any]],
    corpus: list[dict[str, Any]],
    *,
    pool_size: int = 50,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Deterministically pick balanced substantive 512-token chunks across corpus docs."""
    rng = random.Random(seed)
    lang_map = {str(d["doc_id"]): str(d["lang"]) for d in corpus}
    by_doc: dict[str, list[dict[str, Any]]] = {}
    for ch in chunks_512:
        if _is_substantive_chunk(ch):
            by_doc.setdefault(str(ch["doc_id"]), []).append(ch)
    selected: list[dict[str, Any]] = []
    seen_cids: set[str] = set()
    doc_ids = sorted(by_doc.keys())
    rng.shuffle(doc_ids)
    for did in doc_ids:
        if len(selected) >= pool_size:
            break
        opts = sorted(by_doc[did], key=lambda c: (not bool(c.get("title_path")), c["chunk_id"]))
        pick = opts[0]
        selected.append({**pick, "lang": lang_map.get(did, "en")})
        seen_cids.add(str(pick["chunk_id"]))
    rest = [
        {**ch, "lang": lang_map.get(str(ch["doc_id"]), "en")}
        for did in doc_ids
        for ch in by_doc[did]
        if str(ch["chunk_id"]) not in seen_cids
    ]
    rng.shuffle(rest)
    for ch in rest:
        if len(selected) >= pool_size:
            break
        selected.append(ch)
    return selected


def _build_synth_prompt(chunk_text: str, lang: str) -> tuple[str, str]:
    sys_msg = (
        "You create realistic developer search queries for RAG retrieval benchmarking. "
        "Output ONLY a valid JSON array with no markdown or extra commentary."
    )
    if lang == "zh":
        user_msg = (
            "请基于下面这段技术文档，反向生成 3 条真实的口语化开发者提问（style 为 colloquial）。\n"
            "必须严格遵守三条硬约束：\n"
            "1. 先用日常说法/开发痛点提问，不要用书面定义腔；\n"
            "2. 禁止直接引用原文连续 8 个以上汉字；\n"
            "3. 必须能只靠下面这段内容完整回答，且每条附带原文中 1 句 25-85 字符的逐字 gold。\n"
            "返回 JSON 数组，每项格式："
            '{"query":"...","gold":"...","category":"concept|api_usage|configuration|troubleshooting"}\n\n'
            f"文档片段：\n{chunk_text}"
        )
    else:
        user_msg = (
            "Generate 3 realistic everyday colloquial developer questions from the passage below.\n"
            "Follow all 3 hard constraints strictly:\n"
            "1. Ask in casual, goal-oriented developer speech (no textbook definitions);\n"
            "2. Do NOT copy more than 4 consecutive words verbatim from the passage;\n"
            "3. Must be answerable solely from the passage, with one verbatim 25-85 char gold.\n"
            "Return a JSON array of objects: "
            '{"query":"...","gold":"...","category":"concept|api_usage|configuration|troubleshooting"}\n\n'
            f"Passage:\n{chunk_text}"
        )
    return sys_msg, user_msg


def _parse_candidates(raw_content: str) -> list[dict[str, Any]]:
    text = raw_content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    match = re.search(r"\[.*\]", text, flags=re.DOTALL)
    if not match:
        return []
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [row for row in parsed if isinstance(row, dict)] if isinstance(parsed, list) else []


def _exceeds_verbatim_copy(query_norm: str, chunk_norm: str, lang: str) -> bool:
    if lang == "zh":
        q_cjk = "".join(_CJK_RE.findall(query_norm))
        c_cjk = "".join(_CJK_RE.findall(chunk_norm))
        return longest_common_substring_len(q_cjk, c_cjk) > 8
    q_words = _WORD_RE.findall(query_norm)
    c_words = _WORD_RE.findall(chunk_norm)
    if len(q_words) < 5 or len(c_words) < 5:
        return False
    c_grams = {tuple(c_words[i : i + 5]) for i in range(len(c_words) - 4)}
    return any(tuple(q_words[i : i + 5]) in c_grams for i in range(len(q_words) - 4))


def _filter_candidate(
    item: dict[str, Any],
    chunk: dict[str, Any],
    corpus_norms: list[str],
    chunk_norms: dict[int, list[str]],
    seen_queries: set[str],
) -> bool:
    query = str(item.get("query", "")).strip()
    gold = str(item.get("gold", "")).strip()
    if not query or not (20 <= len(gold) <= 100):
        return False
    q_norm, g_norm = normalize_text(query), normalize_text(gold)
    if not q_norm or q_norm in seen_queries:
        return False
    if not any(g_norm in doc for doc in corpus_norms):
        return False
    if not all(any(g_norm in c for c in norms) for norms in chunk_norms.values()):
        return False
    if longest_common_substring_len(q_norm, g_norm) / len(g_norm) > 0.50:
        return False
    chunk_norm = normalize_text(str(chunk.get("text", "")))
    return not _exceeds_verbatim_copy(q_norm, chunk_norm, str(chunk.get("lang", "en")))


def synthesize_queries(
    client: DeepSeekClient,
    chunks_512: list[dict[str, Any]],
    corpus: list[dict[str, Any]],
    chunks_by_budget: dict[int, list[dict[str, Any]]],
    manual_qids: set[str],
    *,
    target_count: int = 105,
    primary_chunks: int = 40,
    seed: int = 42,
    out_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Synthesize validated colloquial queries via DeepSeek from selected 512-token chunks."""
    pool = select_synthesis_chunks(
        chunks_512, corpus, pool_size=max(55, primary_chunks + 15), seed=seed
    )
    corpus_norms = [normalize_text(str(d["text"])) for d in corpus]
    chunk_norms = {
        b: [normalize_text(str(c["text"])) for c in cs] for b, cs in chunks_by_budget.items()
    }
    rows: list[dict[str, Any]] = []
    seen_queries: set[str] = set()
    stats = {
        "chunks_used": 0, "raw_candidates": 0, "kept": 0,
        "dropped": 0, "prompt_tokens": 0, "completion_tokens": 0,
    }
    seq = 1
    for idx, ch in enumerate(pool):
        if idx >= primary_chunks and len(rows) >= target_count:
            break
        sys_msg, user_msg = _build_synth_prompt(str(ch["text"]), str(ch["lang"]))
        res = client.chat(sys_msg, user_msg, temperature=0.0, max_tokens=700)
        stats["chunks_used"] += 1
        stats["prompt_tokens"] += res.prompt_tokens
        stats["completion_tokens"] += res.completion_tokens
        for cand in _parse_candidates(res.content):
            stats["raw_candidates"] += 1
            if not _filter_candidate(cand, ch, corpus_norms, chunk_norms, seen_queries):
                stats["dropped"] += 1
                continue
            while f"s{seq:03d}" in manual_qids:
                seq += 1
            qid, seq = f"s{seq:03d}", seq + 1
            cat = str(cand.get("category", "concept")).strip()
            cat = cat if cat in _VALID_SYNTH_CATS else "concept"
            q_text, g_text = str(cand["query"]).strip(), str(cand["gold"]).strip()
            seen_queries.add(normalize_text(q_text))
            rows.append({
                "qid": qid, "query": q_text, "lang": str(ch["lang"]), "category": cat,
                "style": "colloquial", "gold": [g_text], "note": f"synth from {ch['chunk_id']}",
            })
            stats["kept"] += 1
        if out_path is not None and rows:
            body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
            atomic_write_text(out_path, body)
    return rows, stats
