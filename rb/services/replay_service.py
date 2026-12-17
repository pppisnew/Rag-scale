"""Zero-network single-query S0-S3 cache replay for historical snapshots."""

import json
from pathlib import Path
from typing import Any

import numpy as np

from rb.clients.cache import CacheStore, make_embed_key, make_rerank_key
from rb.config import AppConfig, load_config, load_env_settings
from rb.eval.metrics import find_matched_golds
from rb.index.bm25 import BM25Index
from rb.retrieve.rrf import rrf_fuse
from rb.retrieve.strategies import run_s0
from rb.retrieve.types import Hit


def _load_effective_config(base: Path, snap_dir: Path) -> AppConfig:
    env = load_env_settings(None)
    for candidate in (snap_dir / "config_resolved.json", base / "configs/default.json"):
        if candidate.is_file():
            return load_config(candidate, env=env)
    raise FileNotFoundError("No valid configuration file found for replay")


def _hits_to_dicts(
    hits: list[Hit], text_map: dict[str, str], golds: list[str], top_k: int
) -> list[dict[str, Any]]:
    return [
        {
            "chunk_id": h.chunk_id,
            "rank": h.rank,
            "score": round(float(h.score), 6),
            "matched_golds": find_matched_golds(text_map.get(h.chunk_id, ""), golds),
        }
        for h in hits[:top_k]
    ]


def _replay_s1_from_cache(
    cache: CacheStore, model: str, query: str, chunks: list[dict[str, Any]], top_k: int
) -> tuple[list[Hit] | None, str | None]:
    q_item = cache.get_embedding(make_embed_key(model, query))
    if q_item is None:
        return None, "cache_miss: query embedding absent"
    q_vec = q_item[0]
    scored: list[tuple[str, float]] = []
    for chunk in chunks:
        c_item = cache.get_embedding(make_embed_key(model, str(chunk["text"])))
        if c_item is None:
            return None, f"cache_miss: chunk embedding absent ({chunk['chunk_id']})"
        scored.append((str(chunk["chunk_id"]), float(np.dot(c_item[0], q_vec))))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return [
        Hit(chunk_id=cid, score=score, rank=idx)
        for idx, (cid, score) in enumerate(scored[:top_k], 1)
    ], None


def _replay_s3_from_cache(
    cache: CacheStore, model: str, query: str, s2_hits: list[Hit],
    text_map: dict[str, str], rerank_pool: int, top_k: int,
) -> tuple[list[Hit] | None, str | None]:
    pool = s2_hits[:rerank_pool]
    scored: list[tuple[str, float]] = []
    for hit in pool:
        txt = text_map.get(hit.chunk_id, "")
        item = cache.get_rerank(make_rerank_key(model, query, hit.chunk_id, txt))
        if item is None:
            return None, f"cache_miss: rerank score absent ({hit.chunk_id})"
        scored.append((hit.chunk_id, float(item[0])))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return [
        Hit(chunk_id=cid, score=score, rank=idx)
        for idx, (cid, score) in enumerate(scored[:top_k], 1)
    ], None


def replay_query_hits_from_cache(
    root: Path, snap_dir: Path, q_obj: dict[str, Any], *, budget: int
) -> tuple[dict[str, dict[str, Any]], str]:
    """Replay S0-S3 Top-K hits for one query using local SQLite cache only (zero network)."""
    base = root.resolve()
    chunk_file = base / f"data/chunks_{budget}.json"
    if not chunk_file.is_file():
        return {}, "chunks_missing"
    chunks = json.loads(chunk_file.read_text(encoding="utf-8"))
    text_map = {str(c["chunk_id"]): str(c["text"]) for c in chunks}
    cfg = _load_effective_config(base, snap_dir)
    env = load_env_settings(None)
    query = str(q_obj["query"])
    golds = [str(g) for g in q_obj.get("gold", [])]
    top_k = max(cfg.strategies.k)
    s0_out = run_s0(BM25Index.build(chunks), query, cfg.strategies.recall_k)
    strategies: dict[str, dict[str, Any]] = {
        "S0": {"available": True, "hits": _hits_to_dicts(s0_out.hits, text_map, golds, top_k)}
    }
    cache = CacheStore(env.cache_dir)
    s1_hits, s1_err = _replay_s1_from_cache(
        cache, cfg.models.embed, query, chunks, cfg.strategies.recall_k
    )
    if s1_hits is None:
        strategies["S1"] = {"available": False, "reason": s1_err, "hits": []}
        strategies["S2"] = {"available": False, "reason": s1_err, "hits": []}
        strategies["S3"] = {"available": False, "reason": s1_err, "hits": []}
        return strategies, "cache_miss"
    strategies["S1"] = {"available": True, "hits": _hits_to_dicts(s1_hits, text_map, golds, top_k)}
    s2_hits = rrf_fuse(
        [s0_out.hits, s1_hits], rrf_k=cfg.strategies.rrf_k, top_k=cfg.strategies.recall_k
    )
    strategies["S2"] = {"available": True, "hits": _hits_to_dicts(s2_hits, text_map, golds, top_k)}
    s3_hits, s3_err = _replay_s3_from_cache(
        cache, cfg.models.rerank, query, s2_hits, text_map, cfg.strategies.rerank_pool, top_k
    )
    if s3_hits is None:
        strategies["S3"] = {"available": False, "reason": s3_err, "hits": []}
        return strategies, "cache_replay_partial"
    strategies["S3"] = {"available": True, "hits": _hits_to_dicts(s3_hits, text_map, golds, top_k)}
    return strategies, "cache_replay"
