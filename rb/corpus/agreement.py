"""Annotation quality audit and Cohen's kappa calculation per PRD FR-D6."""

import csv
import json
import random
import re
from pathlib import Path
from typing import Any

from rb.clients.cache import normalize_text
from rb.clients.deepseek import DeepSeekClient
from rb.errors import ValidationError

_LABELS = ("yes", "partial", "no")


def compute_cohen_kappa(
    pairs: list[tuple[str, str]],
    labels: tuple[str, ...] = _LABELS,
) -> dict[str, Any]:
    """Compute 3-class Cohen's kappa, Gwet's AC1, and 3x3 / 2x2 confusion matrices."""
    if not pairs:
        raise ValidationError("No paired annotations for kappa computation")
    n = len(pairs)
    m3 = {a: {b: 0 for b in labels} for a in labels}
    m2 = {"yes": {"yes": 0, "not_yes": 0}, "not_yes": {"yes": 0, "not_yes": 0}}
    for a, b in pairs:
        if a not in m3 or b not in m3:
            raise ValidationError(f"Invalid annotation label in pair: {(a, b)!r}")
        m3[a][b] += 1
        ba = "yes" if a == "yes" else "not_yes"
        bb = "yes" if b == "yes" else "not_yes"
        m2[ba][bb] += 1
    p_o = sum(m3[lbl][lbl] for lbl in labels) / n
    row_m = {a: sum(m3[a][b] for b in labels) for a in labels}
    col_m = {b: sum(m3[a][b] for a in labels) for b in labels}
    p_e = sum(row_m[lbl] * col_m[lbl] for lbl in labels) / (n * n)
    if abs(1.0 - p_e) < 1e-12:
        kappa = 1.0 if abs(p_o - 1.0) < 1e-12 else 0.0
    else:
        kappa = (p_o - p_e) / (1.0 - p_e)
    pis = [(row_m[lbl] + col_m[lbl]) / (2.0 * n) for lbl in labels]
    p_e_ac1 = sum(p * (1.0 - p) for p in pis) / max(1, len(labels) - 1)
    gwet_ac1 = 1.0 if abs(1.0 - p_e_ac1) < 1e-12 else (p_o - p_e_ac1) / (1.0 - p_e_ac1)
    return {
        "n_paired": n,
        "raw_agreement": round(p_o, 6),
        "expected_agreement": round(p_e, 6),
        "cohen_kappa": round(kappa, 6),
        "gwet_ac1": round(gwet_ac1, 6),
        "confusion_matrix_3x3": m3,
        "confusion_matrix_2x2": m2,
    }


def select_blind_audit_qids(
    queries: list[dict[str, Any]], *, count: int = 12, seed: int = 42
) -> list[str]:
    """Deterministically pick 12 stratified qids covering categories, langs, and styles."""
    rng = random.Random(seed)
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for q in queries:
        by_cat.setdefault(str(q["category"]), []).append(q)
    picked: list[str] = []
    seen: set[str] = set()
    for cat in sorted(by_cat):
        items = list(by_cat[cat])
        rng.shuffle(items)
        for item in items[:2]:
            qid = str(item["qid"])
            picked.append(qid)
            seen.add(qid)
    rest = [str(q["qid"]) for q in queries if str(q["qid"]) not in seen]
    rng.shuffle(rest)
    for qid in rest:
        if len(picked) >= count:
            break
        picked.append(qid)
    return sorted(picked[:count])


def _find_context_chunks(golds: list[str], chunks_256: list[dict[str, Any]]) -> str:
    chunk_norms = [(c["chunk_id"], c["text"], normalize_text(c["text"])) for c in chunks_256]
    parts: list[str] = []
    used_ids: set[str] = set()
    for gold in golds:
        gn = normalize_text(gold)
        for cid, raw_txt, norm_txt in chunk_norms:
            if gn in norm_txt and cid not in used_ids:
                used_ids.add(cid)
                parts.append(f"[{cid}]\n{raw_txt}")
                break
    return "\n\n".join(parts)


def run_blind_second_rater(
    client: DeepSeekClient,
    queries: list[dict[str, Any]],
    chunks_256: list[dict[str, Any]],
    qids: list[str],
    *,
    rater_name: str = "deepseek_blind",
) -> list[dict[str, str]]:
    """Run independent blind second rater seeing only query, gold, and source chunk."""
    q_map = {str(q["qid"]): q for q in queries}
    sys_msg = (
        "You are an independent QA dataset auditor. Judge whether the provided gold excerpt(s) "
        "within the retrieved chunk truly answer the user query. Return ONLY JSON: "
        '{"label":"yes|partial|no","note":"brief reason"}.'
    )
    rows: list[dict[str, str]] = []
    for qid in qids:
        q = q_map[qid]
        ctx = _find_context_chunks([str(g) for g in q["gold"]], chunks_256)
        user_msg = (
            "Rubric:\n- yes: gold + its chunk directly and completely answer the query.\n"
            "- partial: only half-answered or vague intro sentence.\n"
            "- no: unrelated or fails to answer.\n\n"
            f"Query: {q['query']}\nGold(s): {json.dumps(q['gold'], ensure_ascii=False)}\n"
            f"Source chunk(s):\n{ctx}"
        )
        res = client.chat(sys_msg, user_msg, temperature=0.0, max_tokens=180)
        match = re.search(r"\{.*\}", res.content, flags=re.DOTALL)
        parsed = json.loads(match.group(0)) if match else {}
        label = str(parsed.get("label", "partial")).strip().lower()
        if label not in _LABELS:
            label = "partial"
        rows.append(
            {"qid": qid, "rater": rater_name, "label": label, "note": str(parsed.get("note", ""))}
        )
    return rows


def evaluate_spotcheck_csv(
    csv_path: Path,
    *,
    primary_rater: str = "pengchao",
    secondary_rater: str = "deepseek_blind",
    expected_primary: int = 50,
    min_secondary: int = 12,
) -> dict[str, Any]:
    """Evaluate FR-D6 spotcheck.csv coverage, paired Cohen's kappa, and disagreement list."""
    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    p_map = {
        r["qid"]: r["label"].strip().lower()
        for r in rows
        if r.get("rater") == primary_rater and r.get("label", "").strip()
    }
    s_map = {
        r["qid"]: (r["label"].strip().lower(), r.get("note", "").strip())
        for r in rows
        if r.get("rater") == secondary_rater and r.get("label", "").strip()
    }
    shared = sorted(set(p_map) & set(s_map))
    pairs = [(p_map[qid], s_map[qid][0]) for qid in shared]
    kappa_info = compute_cohen_kappa(pairs)
    disagreements = [
        {"qid": qid, "primary": p_map[qid], "secondary": s_map[qid][0], "note": s_map[qid][1]}
        for qid in shared
        if p_map[qid] != s_map[qid][0]
    ]
    passed = (
        len(p_map) == expected_primary
        and len(s_map) >= min_secondary
        and kappa_info["cohen_kappa"] >= 0.6
    )
    return {
        "primary_rater": primary_rater,
        "secondary_rater": secondary_rater,
        "primary_coverage": len(p_map),
        "secondary_coverage": len(s_map),
        "disagreements": disagreements,
        "passed": passed,
        **kappa_info,
    }
