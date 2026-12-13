"""Unit tests for M3 synthetic query generation, FR-D5 validation, and FR-D6 kappa."""

import csv
import json
from pathlib import Path

from rb.clients.deepseek import ChatResult
from rb.corpus.agreement import compute_cohen_kappa, evaluate_spotcheck_csv, select_blind_audit_qids
from rb.corpus.synthesize import synthesize_queries
from rb.corpus.validate import validate_synthetic


class _FakeDeepSeekClient:
    def __init__(self, payloads: list[list[dict[str, str]]]) -> None:
        self._payloads = payloads
        self._idx = 0

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.0,
        max_tokens: int = 700,
    ) -> ChatResult:
        item = self._payloads[min(self._idx, len(self._payloads) - 1)]
        self._idx += 1
        return ChatResult(
            content=json.dumps(item, ensure_ascii=False),
            prompt_tokens=100,
            completion_tokens=50,
        )


def test_synthesize_queries_filters_copy_length_and_missing(tmp_path: Path) -> None:
    g1 = "Chunking splits long documents into searchable pieces for retrieval."
    g2 = "Hybrid fusion combines sparse and dense retrieval scores reliably."
    chunk_text = f"# Guide\n{g1} {g2} " + ("Extra background text on indexing. " * 25)
    corpus = [{"doc_id": "g", "lang": "en", "text": chunk_text}]
    chunks_512 = [
        {
            "chunk_id": "g#0000", "doc_id": "g", "title_path": "Guide",
            "n_tokens": 180, "text": chunk_text,
        }
    ]
    chunks_by_budget = {256: chunks_512, 512: chunks_512, 1024: chunks_512}
    fake_payload = [
        {
            "query": "How do I break big docs down before searching?",
            "gold": g1,
            "category": "concept",
        },
        {
            "query": "How do I combine keyword and vector rankings?",
            "gold": g2,
            "category": "api_usage",
        },
        {
            "query": "Why does Hybrid fusion combines sparse and dense retrieval work?",
            "gold": g2,
            "category": "concept",
        },
        {"query": "Too short gold test?", "gold": "short", "category": "concept"},
        {
            "query": "Missing gold test question?",
            "gold": "This text is nowhere in the corpus at all.",
            "category": "concept",
        },
    ]
    out_file = tmp_path / "syn.jsonl"
    rows, stats = synthesize_queries(
        _FakeDeepSeekClient([fake_payload]),  # type: ignore[arg-type]
        chunks_512,
        corpus,
        chunks_by_budget,
        {"q01"},
        target_count=5,
        primary_chunks=1,
        out_path=out_file,
    )
    assert len(rows) == 2
    assert [r["qid"] for r in rows] == ["s001", "s002"]
    assert all(r["style"] == "colloquial" for r in rows)
    assert stats["dropped"] == 3
    assert out_file.is_file()


def test_synthesize_rejects_chinese_verbatim_copy_over_8_chars() -> None:
    g_zh = "文件会先存储在内存中，直到达到最大上限，超过该上限后会写入磁盘。"
    txt = f"# 文件上传\n{g_zh}" + ("补充说明并发上传与磁盘缓冲策略。" * 15)
    corpus = [{"doc_id": "u", "lang": "zh", "text": txt}]
    ch = [
        {
            "chunk_id": "u#0000", "doc_id": "u", "title_path": "文件上传",
            "n_tokens": 160, "text": txt,
        }
    ]
    payload = [
        {"query": "上传大附件时如何避免内存被打爆？", "gold": g_zh, "category": "troubleshooting"},
        {
            "query": "文件会先存储在内存中直到达到最大上限怎么办？",
            "gold": g_zh,
            "category": "troubleshooting",
        },
    ]
    rows, stats = synthesize_queries(
        _FakeDeepSeekClient([payload]),  # type: ignore[arg-type]
        ch,
        corpus,
        {256: ch, 512: ch, 1024: ch},
        set(),
        target_count=5,
        primary_chunks=1,
    )
    assert len(rows) == 1
    assert rows[0]["qid"] == "s001"
    assert stats["dropped"] == 1


def test_validate_synthetic_enforces_fr_d5() -> None:
    g1 = "Chunking splits long documents into searchable pieces for retrieval."
    corpus = [{"doc_id": "g", "text": g1}]
    chunks = {256: [{"chunk_id": "g#0000", "text": g1}]}
    valid_rows = [
        {
            "qid": f"s{i + 1:03d}",
            "query": f"Question {i} about doc processing?",
            "style": "colloquial",
            "gold": [g1],
        }
        for i in range(100)
    ]
    assert validate_synthetic(valid_rows, corpus, chunks, {"q01"})["valid"] is True
    assert validate_synthetic(valid_rows[:99], corpus, chunks, {"q01"})["valid"] is False

    bad_prefix = [dict(r) for r in valid_rows]
    bad_prefix[0]["qid"] = "x001"
    assert validate_synthetic(bad_prefix, corpus, chunks, {"q01"})["valid"] is False

    collide = [dict(r) for r in valid_rows]
    assert validate_synthetic(collide, corpus, chunks, {"s001"})["valid"] is False


def test_compute_cohen_kappa_and_evaluate_spotcheck_csv(tmp_path: Path) -> None:
    # Hand calculation: 10 yes/yes, 1 yes/partial, 1 partial/partial -> p_o = 11/12
    pairs = [("yes", "yes")] * 10 + [("yes", "partial"), ("partial", "partial")]
    res = compute_cohen_kappa(pairs)
    # p_e = (11*10 + 1*2) / 144 = 112/144; kappa = (132/144 - 112/144) / (32/144) = 20/32 = 0.625
    assert abs(res["cohen_kappa"] - 0.625) < 1e-6
    assert res["confusion_matrix_2x2"]["yes"]["not_yes"] == 1

    unanimous = compute_cohen_kappa([("yes", "yes")] * 12)
    assert unanimous["cohen_kappa"] == 1.0
    assert unanimous["gwet_ac1"] == 1.0

    csv_path = tmp_path / "spotcheck.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["qid", "rater", "label", "note"])
        for i in range(50):
            w.writerow([f"q{i + 1:02d}", "pengchao", "yes", ""])
        for i in range(12):
            lbl = "partial" if i == 0 else "yes"
            w.writerow([f"q{i + 1:02d}", "deepseek_blind", lbl, "check"])
    # 11 yes/yes + 1 yes/partial -> p_e = 11/12, p_o = 11/12 -> kappa = 0.0 (prevalence paradox)
    audit = evaluate_spotcheck_csv(csv_path)
    assert audit["primary_coverage"] == 50
    assert audit["secondary_coverage"] == 12
    assert len(audit["disagreements"]) == 1
    assert audit["passed"] is False

    cats = ["concept", "api_usage", "configuration", "troubleshooting", "multi_hop"]
    q_sample = [{"qid": f"q{i + 1:02d}", "category": cats[i // 10]} for i in range(50)]
    picked = select_blind_audit_qids(q_sample, count=12, seed=42)
    assert len(picked) == 12
