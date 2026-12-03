"""Query dataset and gold substring verification per PRD FR-D4."""

import json
from pathlib import Path
from typing import Any

from rb.clients.cache import normalize_text
from rb.errors import ValidationError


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


def validate_queries(
    queries: list[dict[str, Any]],
    corpus: list[dict[str, Any]],
    chunks_by_budget: dict[int, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Validate qid uniqueness, gold lengths, corpus/chunk substring coverage, and LCS."""
    corpus_norms = [normalize_text(d["text"]) for d in corpus]
    chunk_norms = {
        b: [normalize_text(c["text"]) for c in chunks] for b, chunks in chunks_by_budget.items()
    }
    seen_qids: set[str] = set()
    issues: list[str] = []
    corpus_missing = 0
    chunk_missing = 0
    for row in queries:
        qid = str(row.get("qid", ""))
        if not qid or qid in seen_qids:
            issues.append(f"Duplicate or empty qid: {qid!r}")
        seen_qids.add(qid)
        q_norm = normalize_text(str(row.get("query", "")))
        golds = row.get("gold", [])
        if not isinstance(golds, list) or not golds:
            issues.append(f"{qid}: gold list empty")
            continue
        for gold in golds:
            c_miss, k_miss, g_issues = _check_gold_entry(
                qid, q_norm, str(gold), corpus_norms, chunk_norms
            )
            corpus_missing += int(c_miss)
            chunk_missing += int(k_miss)
            issues.extend(g_issues)
    return {
        "total_queries": len(queries),
        "corpus_missing": corpus_missing,
        "chunk_missing": chunk_missing,
        "valid": len(issues) == 0,
        "issues": issues,
    }
