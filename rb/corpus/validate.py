"""Query dataset and gold substring verification per PRD FR-D4."""

import json
from pathlib import Path
from typing import Any

from rb.clients.cache import normalize_text
from rb.corpus.chunk import count_tokens
from rb.corpus.clean import count_top_level_sections
from rb.errors import ValidationError

_REQUIRED_DOC_KEYS = ("doc_id", "title", "url", "lang", "char_count", "fetched_at", "text")
_REQUIRED_CHUNK_KEYS = ("chunk_id", "doc_id", "title_path", "n_tokens", "text")
_VALID_CATEGORIES = ("concept", "api_usage", "configuration", "troubleshooting", "multi_hop")
_VALID_STYLES = ("terminology", "colloquial")
_VALID_LANGS = ("zh", "en")
_DEFAULT_MIN_CHUNKS = {256: 600, 512: 300, 1024: 150}


def load_queries_jsonl(path: Path) -> list[dict[str, Any]]:
    """Load queries from a JSONL file."""
    if not path.is_file():
        raise ValidationError(f"Queries file not found: {path}", code="ERR_VALIDATION_MISSING")
    rows: list[dict[str, Any]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"Invalid JSONL at {path}:{lineno}: {exc}") from exc
        rows.append(obj)
    return rows


def longest_common_substring_len(a: str, b: str) -> int:
    """Compute character length of longest common substring between two strings."""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for ch_a in a:
        curr = [0] * (len(b) + 1)
        for j, ch_b in enumerate(b, start=1):
            if ch_a == ch_b:
                val = prev[j - 1] + 1
                curr[j] = val
                if val > best:
                    best = val
        prev = curr
    return best


def _check_gold_entry(
    qid: str,
    query_norm: str,
    gold: str,
    corpus_norms: list[str],
    chunk_norms_by_budget: dict[int, list[str]],
) -> tuple[bool, bool, list[str]]:
    issues: list[str] = []
    if not (20 <= len(gold) <= 100):
        issues.append(f"{qid}: gold length {len(gold)} outside [20, 100]")
    g_norm = normalize_text(gold)
    in_corpus = any(g_norm in doc_txt for doc_txt in corpus_norms)
    if not in_corpus:
        issues.append(f"{qid}: gold missing from corpus: {gold[:40]!r}")
    in_all_budgets = True
    for budget, c_norms in chunk_norms_by_budget.items():
        if not any(g_norm in chunk_txt for chunk_txt in c_norms):
            in_all_budgets = False
            issues.append(f"{qid}: gold missing from chunks_{budget}: {gold[:40]!r}")
    lcs = longest_common_substring_len(query_norm, g_norm)
    if g_norm and (lcs / len(g_norm)) > 0.50:
        issues.append(f"{qid}: query-gold LCS ratio {lcs / len(g_norm):.2f} > 0.50")
    return not in_corpus, not in_all_budgets, issues


def _check_manual_distribution(
    queries: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, int]], list[str]]:
    issues: list[str] = []
    if len(queries) != 50:
        issues.append(f"manual query count {len(queries)} != 50")
    cats = {k: 0 for k in _VALID_CATEGORIES}
    styles = {k: 0 for k in _VALID_STYLES}
    langs = {k: 0 for k in _VALID_LANGS}
    for row in queries:
        qid = str(row.get("qid", ""))
        cat = str(row.get("category", ""))
        style = str(row.get("style", ""))
        lang = str(row.get("lang", ""))
        if cat not in cats:
            issues.append(f"{qid}: invalid category {cat!r}")
        else:
            cats[cat] += 1
        if style not in styles:
            issues.append(f"{qid}: invalid style {style!r}")
        else:
            styles[style] += 1
        if lang not in langs:
            issues.append(f"{qid}: invalid lang {lang!r}")
        else:
            langs[lang] += 1
        golds = row.get("gold", [])
        if cat == "multi_hop" and isinstance(golds, list) and len(golds) < 2:
            issues.append(f"{qid}: multi_hop requires >= 2 gold entries")
    for cat, cnt in cats.items():
        if cnt != 10:
            issues.append(f"category {cat!r} count {cnt} != 10")
    if langs["zh"] < 20 or langs["en"] < 20:
        issues.append(f"lang counts zh={langs['zh']}, en={langs['en']} require >= 20 each")
    if styles["terminology"] != 25 or styles["colloquial"] != 25:
        issues.append(f"style counts {styles} require 25 terminology and 25 colloquial")
    return {"category": cats, "style": styles, "lang": langs}, issues


def validate_queries(
    queries: list[dict[str, Any]],
    corpus: list[dict[str, Any]],
    chunks_by_budget: dict[int, list[dict[str, Any]]],
    *,
    strict_manual: bool = False,
) -> dict[str, Any]:
    """Validate qid uniqueness, gold lengths, corpus/chunk substring coverage, and LCS."""
    corpus_norms = [normalize_text(d["text"]) for d in corpus]
    chunk_norms = {
        b: [normalize_text(c["text"]) for c in chunks] for b, chunks in chunks_by_budget.items()
    }
    seen_qids: set[str] = set()
    issues: list[str] = []
    corpus_missing, chunk_missing = 0, 0
    for row in queries:
        qid = str(row.get("qid", ""))
        if not qid or qid in seen_qids:
            issues.append(f"Duplicate or empty qid: {qid!r}")
        seen_qids.add(qid)
        q_norm = normalize_text(str(row.get("query", "")))
        golds = row.get("gold", [])
        if not isinstance(golds, list) or not (1 <= len(golds) <= 3):
            issues.append(f"{qid}: gold list must contain 1-3 items")
            continue
        for gold in golds:
            c_miss, k_miss, g_issues = _check_gold_entry(
                qid, q_norm, str(gold), corpus_norms, chunk_norms
            )
            corpus_missing += int(c_miss)
            chunk_missing += int(k_miss)
            issues.extend(g_issues)
    out: dict[str, Any] = {
        "total_queries": len(queries),
        "corpus_missing": corpus_missing,
        "chunk_missing": chunk_missing,
    }
    if strict_manual:
        dist, dist_issues = _check_manual_distribution(queries)
        issues.extend(dist_issues)
        out["distributions"] = dist
    out["valid"] = len(issues) == 0
    out["issues"] = issues
    return out


def _validate_single_budget(
    budget: int,
    chunks: list[dict[str, Any]],
    *,
    min_tokens: int,
    min_tp_rate: float,
    min_required: int | None,
    max_count: int,
) -> tuple[dict[str, Any], list[str]]:
    issues: list[str] = []
    seen_raw: set[str] = set()
    seen_norm: set[str] = set()
    doc_seq: dict[str, int] = {}
    over, under, exact_dups, norm_dups, non_empty_tp = 0, 0, 0, 0, 0
    for row in chunks:
        cid = str(row.get("chunk_id", ""))
        missing = [k for k in _REQUIRED_CHUNK_KEYS if k not in row]
        if missing:
            issues.append(f"b={budget} {cid or '<unknown>'}: missing keys {missing}")
        did = str(row.get("doc_id", ""))
        expected_seq = doc_seq.get(did, 0)
        if cid != f"{did}#{expected_seq:04d}":
            issues.append(f"b={budget} {cid!r} != expected {did}#{expected_seq:04d}")
        doc_seq[did] = expected_seq + 1
        txt = str(row.get("text", ""))
        ntok = int(row.get("n_tokens", 0))
        if ntok > budget or count_tokens(txt) != ntok:
            over += 1
        if ntok < min_tokens:
            under += 1
        if txt in seen_raw:
            exact_dups += 1
        seen_raw.add(txt)
        norm = normalize_text(txt)
        if norm in seen_norm:
            norm_dups += 1
        seen_norm.add(norm)
        if str(row.get("title_path", "")).strip():
            non_empty_tp += 1
    total = len(chunks)
    tp_rate = (non_empty_tp / total) if total else 0.0
    if over:
        issues.append(f"b={budget}: {over} over-budget or mismatched n_tokens chunks")
    if under:
        issues.append(f"b={budget}: {under} chunks < {min_tokens} tokens")
    if exact_dups or norm_dups:
        issues.append(f"b={budget}: duplicate chunks exact={exact_dups} norm={norm_dups}")
    if tp_rate < min_tp_rate:
        issues.append(f"b={budget}: title_path non-empty rate {tp_rate:.4f} < {min_tp_rate}")
    if min_required is not None and total < min_required:
        issues.append(f"b={budget}: total {total} < {min_required}")
    if total > max_count:
        issues.append(f"b={budget}: total {total} > {max_count}")
    stats = {
        "total": total, "over_budget": over, "under_min": under,
        "exact_dups": exact_dups, "norm_dups": norm_dups, "title_path_rate": round(tp_rate, 4),
    }
    return stats, issues


def validate_chunks(
    chunks_by_budget: dict[int, list[dict[str, Any]]],
    *,
    min_tokens: int = 20,
    min_tp_rate: float = 0.95,
    min_counts: dict[int, int] | None = None,
    max_count: int = 1500,
) -> dict[str, Any]:
    """Validate chunk counts, token bounds, uniqueness, title_path rate, and chunk_ids."""
    effective_mins = _DEFAULT_MIN_CHUNKS if min_counts is None else min_counts
    per_budget: dict[str, Any] = {}
    issues: list[str] = []
    for budget in sorted(chunks_by_budget):
        stats, b_issues = _validate_single_budget(
            budget, chunks_by_budget[budget],
            min_tokens=min_tokens, min_tp_rate=min_tp_rate,
            min_required=effective_mins.get(budget), max_count=max_count,
        )
        per_budget[str(budget)] = stats
        issues.extend(b_issues)
    return {"valid": len(issues) == 0, "budgets": per_budget, "issues": issues}


def validate_synthetic(
    queries: list[dict[str, Any]],
    corpus: list[dict[str, Any]],
    chunks_by_budget: dict[int, list[dict[str, Any]]],
    manual_qids: set[str],
    *,
    min_count: int = 100,
) -> dict[str, Any]:
    """Validate synthetic queries against PRD FR-D5 acceptance criteria."""
    base = validate_queries(queries, corpus, chunks_by_budget, strict_manual=False)
    issues = list(base["issues"])
    if len(queries) < min_count:
        issues.append(f"synthetic query count {len(queries)} < {min_count}")
    for row in queries:
        qid = str(row.get("qid", ""))
        if not qid.startswith("s"):
            issues.append(f"{qid!r}: synthetic qid must start with 's'")
        if qid in manual_qids:
            issues.append(f"{qid!r}: synthetic qid collides with manual queries")
        if row.get("style") != "colloquial":
            issues.append(f"{qid}: synthetic style {row.get('style')!r} != 'colloquial'")
    return {
        "total_queries": len(queries),
        "corpus_missing": base["corpus_missing"],
        "chunk_missing": base["chunk_missing"],
        "valid": len(issues) == 0,
        "issues": issues,
    }


def _check_single_doc(
    doc: dict[str, Any],
    seen_ids: set[str],
    min_doc_chars: int,
    min_top_sections: int,
) -> tuple[int, int, int, int, list[str]]:
    issues: list[str] = []
    doc_id = str(doc.get("doc_id", ""))
    missing_keys = [k for k in _REQUIRED_DOC_KEYS if k not in doc]
    if missing_keys:
        issues.append(f"{doc_id or '<unknown>'}: missing required keys {missing_keys}")
    if not doc_id or doc_id in seen_ids:
        issues.append(f"Duplicate or empty doc_id: {doc_id!r}")
    seen_ids.add(doc_id)
    text = str(doc.get("text", ""))
    if len(text) < min_doc_chars:
        issues.append(f"{doc_id}: len(text) {len(text)} < {min_doc_chars}")
    if doc.get("char_count") != len(text):
        issues.append(f"{doc_id}: char_count {doc.get('char_count')} != len(text) {len(text)}")
    if doc.get("lang") not in {"zh", "en"}:
        issues.append(f"{doc_id}: invalid lang {doc.get('lang')!r}")
    direct_links = text.count("Direct link to")
    if direct_links > 0:
        issues.append(f"{doc_id}: found {direct_links} 'Direct link to' occurrences")
    top_sections = count_top_level_sections(text)
    if top_sections < min_top_sections:
        issues.append(f"{doc_id}: top_level_sections {top_sections} < {min_top_sections}")
    return len(text), text.count("\ufffd"), direct_links, top_sections, issues


def _check_clean_report(
    clean_report: dict[str, Any],
    doc_count: int,
    max_fffd_ratio: float,
    min_top_sections: int,
    max_reduction_pct: float,
) -> list[str]:
    issues: list[str] = []
    if clean_report.get("total_docs") != doc_count:
        issues.append(f"clean_report total_docs {clean_report.get('total_docs')} != {doc_count}")
    if not str(clean_report.get("formula", "")).strip():
        issues.append("clean_report missing non-empty formula")
    fffd = float(clean_report.get("fffd_ratio", 1.0))
    if fffd >= max_fffd_ratio:
        issues.append(f"clean_report fffd_ratio {fffd} >= {max_fffd_ratio}")
    total_red = float(clean_report.get("total_reduction_pct", -1.0))
    if not (0.0 <= total_red <= max_reduction_pct):
        issues.append(f"clean_report total_reduction_pct {total_red} > {max_reduction_pct}")
    for row in clean_report.get("docs", []):
        did = row.get("doc_id", "<unknown>")
        red = float(row.get("reduction_pct", -1.0))
        if not (0.0 <= red <= max_reduction_pct):
            issues.append(f"clean_report {did}: reduction_pct {red} > {max_reduction_pct}")
        if int(row.get("direct_link_count", 0)) != 0:
            issues.append(f"clean_report {did}: direct_link_count != 0")
        if int(row.get("top_level_sections", 0)) < min_top_sections:
            issues.append(f"clean_report {did}: top_level_sections < {min_top_sections}")
    return issues


def _check_corpus_aggregates(
    doc_count: int,
    total_chars: int,
    total_fffd: int,
    lang_counts: dict[str, int],
    *,
    expected_docs: int,
    min_total_chars: int,
    max_total_chars: int,
    min_zh: int,
    min_en: int,
    max_fffd_ratio: float,
) -> tuple[float, list[str]]:
    issues: list[str] = []
    if doc_count != expected_docs:
        issues.append(f"doc_count {doc_count} != {expected_docs}")
    if not (min_total_chars <= total_chars <= max_total_chars):
        issues.append(f"total_chars {total_chars} outside [{min_total_chars}, {max_total_chars}]")
    if lang_counts["zh"] < min_zh:
        issues.append(f"zh count {lang_counts['zh']} < {min_zh}")
    if lang_counts["en"] < min_en:
        issues.append(f"en count {lang_counts['en']} < {min_en}")
    fffd_ratio = (total_fffd / total_chars) if total_chars else 0.0
    if fffd_ratio >= max_fffd_ratio:
        issues.append(f"fffd_ratio {fffd_ratio:.6f} >= {max_fffd_ratio}")
    return fffd_ratio, issues


def validate_corpus(
    corpus: list[dict[str, Any]],
    clean_report: dict[str, Any] | None = None,
    *,
    expected_docs: int = 35,
    min_doc_chars: int = 3000,
    min_total_chars: int = 250_000,
    max_total_chars: int = 400_000,
    min_zh: int = 10,
    min_en: int = 20,
    max_fffd_ratio: float = 0.001,
    min_top_sections: int = 2,
    max_reduction_pct: float = 35.0,
) -> dict[str, Any]:
    """Validate corpus and optional clean_report against PRD FR-D1 and FR-D2 criteria."""
    issues: list[str] = []
    seen_ids: set[str] = set()
    lang_counts = {"zh": 0, "en": 0}
    total_chars, total_fffd, total_direct_links = 0, 0, 0
    doc_lens, top_counts = [], []
    for doc in corpus:
        c_len, fffd, links, tops, d_issues = _check_single_doc(
            doc, seen_ids, min_doc_chars, min_top_sections
        )
        total_chars, total_fffd, total_direct_links = (
            total_chars + c_len,
            total_fffd + fffd,
            total_direct_links + links,
        )
        doc_lens.append(c_len)
        top_counts.append(tops)
        if doc.get("lang") in lang_counts:
            lang_counts[str(doc["lang"])] += 1
        issues.extend(d_issues)
    fffd_ratio, agg_issues = _check_corpus_aggregates(
        len(corpus), total_chars, total_fffd, lang_counts,
        expected_docs=expected_docs, min_total_chars=min_total_chars,
        max_total_chars=max_total_chars, min_zh=min_zh, min_en=min_en,
        max_fffd_ratio=max_fffd_ratio,
    )
    issues.extend(agg_issues)
    if clean_report is not None:
        issues.extend(_check_clean_report(
            clean_report, len(corpus), max_fffd_ratio, min_top_sections, max_reduction_pct
        ))
    return {
        "valid": len(issues) == 0, "doc_count": len(corpus), "total_chars": total_chars,
        "lang_counts": lang_counts, "min_doc_chars": min(doc_lens) if doc_lens else 0,
        "max_doc_chars": max(doc_lens) if doc_lens else 0, "fffd_ratio": fffd_ratio,
        "direct_link_count": total_direct_links,
        "min_top_level_sections": min(top_counts) if top_counts else 0, "issues": issues,
    }
