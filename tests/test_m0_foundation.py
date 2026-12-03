"""M0 unit and contract tests for config, cache, clients, CLI, and AST gates."""

import json
from pathlib import Path

import numpy as np
import pytest

from adapters.cli.main import main as cli_main
from rb.clients.cache import CacheStore, make_embed_key, make_rerank_key
from rb.clients.siliconflow import EMBED_DIM, SiliconFlowClient, placeholder_embedding
from rb.config import load_config, load_env_settings
from rb.errors import ConfigError
from scripts.arch_check import check_repo

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_default_config_loads() -> None:
    cfg = load_config(REPO_ROOT / "configs/default.json")
    assert cfg.seed == 42
    assert cfg.strategies.recall_k == 100
    assert cfg.bootstrap.equivalence_threshold == 0.03
    assert cfg.models.generate == "deepseek-chat"


def test_config_rejects_missing_unknown_and_bool_int(tmp_path: Path) -> None:
    base = json.loads((REPO_ROOT / "configs/default.json").read_text(encoding="utf-8"))

    missing = json.loads(json.dumps(base))
    del missing["models"]["embed"]
    p_missing = tmp_path / "missing.json"
    p_missing.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ConfigError) as exc_info:
        load_config(p_missing)
    assert "models.embed" in str(exc_info.value)

    unknown = json.loads(json.dumps(base))
    unknown["models"]["extra_field"] = 1
    p_unknown = tmp_path / "unknown.json"
    p_unknown.write_text(json.dumps(unknown), encoding="utf-8")
    with pytest.raises(ConfigError) as exc_info2:
        load_config(p_unknown)
    assert "models.extra_field" in str(exc_info2.value)

    bad_bool = json.loads(json.dumps(base))
    bad_bool["seed"] = True
    p_bool = tmp_path / "bool.json"
    p_bool.write_text(json.dumps(bad_bool), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p_bool)


def test_placeholder_embedding_deterministic_and_normalized() -> None:
    v1 = placeholder_embedding("BAAI/bge-m3", "test text")
    v2 = placeholder_embedding("BAAI/bge-m3", "test text")
    assert v1.shape == (EMBED_DIM,)
    assert np.allclose(v1, v2)
    assert pytest.approx(1.0, abs=1e-5) == float(np.linalg.norm(v1))


def test_cache_store_roundtrip(tmp_path: Path) -> None:
    store = CacheStore(tmp_path)
    vec = placeholder_embedding("BAAI/bge-m3", "chunk alpha")
    ekey = make_embed_key("BAAI/bge-m3", "  Chunk   Alpha ")
    store.put_embedding(ekey, "BAAI/bge-m3", vec, 4)
    loaded = store.get_embedding(ekey)
    assert loaded is not None
    assert loaded[1] == 4
    assert np.allclose(loaded[0], vec)

    rkey = make_rerank_key("BAAI/bge-reranker-v2-m3", "q", "doc#0001", "chunk alpha")
    store.put_rerank(rkey, "BAAI/bge-reranker-v2-m3", 0.9123, 2, 4)
    rloaded = store.get_rerank(rkey)
    assert rloaded is not None
    assert pytest.approx(0.9123, abs=1e-6) == rloaded[0]


def test_siliconflow_offline_fallback(tmp_path: Path) -> None:
    cfg = load_config(REPO_ROOT / "configs/default.json")
    client = SiliconFlowClient(None, "https://api.siliconflow.cn/v1", cfg.models, cfg.retry, None)
    emb = client.embed(["hello world"])
    assert emb.is_placeholder is True
    assert emb.vectors.shape == (1, EMBED_DIM)
    rr = client.rerank("hello", [("doc#0001", "hello world")])
    assert rr.available is False


def test_env_settings_redacts_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sk-secret-value-1234")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    env = load_env_settings(tmp_path / ".env")
    redacted = env.redacted_dict()
    assert redacted["siliconflow_api_key_set"] is True
    assert "sk-secret-value-1234" not in json.dumps(redacted)
    assert redacted["deepseek_api_key_set"] is False


def test_cli_doctor_json_keyless(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("EMBED_MODEL", raising=False)
    monkeypatch.delenv("RERANK_MODEL", raising=False)
    monkeypatch.delenv("GENERATE_MODEL", raising=False)
    exit_code = cli_main(
        [
            "doctor",
            "--config",
            str(REPO_ROOT / "configs/default.json"),
            "--dotenv",
            str(tmp_path / "missing.env"),
            "--json",
        ]
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "1.0"
    assert payload["status"] == "ok"
    assert payload["code"] == "OK_OFFLINE_FALLBACK"
    assert payload["data"]["active_models"]["embed"] == "BAAI/bge-m3"


def test_model_selection_env_precedence_and_null_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text(
        "EMBED_MODEL=dotenv/embed\nRERANK_MODEL=dotenv/rerank\nGENERATE_MODEL=dotenv/gen\n",
        encoding="utf-8",
    )
    base = json.loads((REPO_ROOT / "configs/default.json").read_text(encoding="utf-8"))
    base["models"]["embed"] = None
    del base["models"]["rerank"]
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps(base), encoding="utf-8")

    monkeypatch.delenv("EMBED_MODEL", raising=False)
    monkeypatch.delenv("RERANK_MODEL", raising=False)
    monkeypatch.delenv("GENERATE_MODEL", raising=False)
    env1 = load_env_settings(dotenv_file)
    cfg1 = load_config(cfg_path, env=env1)
    assert cfg1.models.embed == "dotenv/embed"
    assert cfg1.models.rerank == "dotenv/rerank"
    assert cfg1.models.generate == "dotenv/gen"

    monkeypatch.setenv("EMBED_MODEL", "os/embed")
    env2 = load_env_settings(dotenv_file)
    cfg2 = load_config(cfg_path, env=env2)
    assert cfg2.models.embed == "os/embed"
    assert cfg2.models.rerank == "dotenv/rerank"

    rc = cli_main(
        ["doctor", "--config", str(cfg_path), "--dotenv", str(dotenv_file), "--json"]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["active_models"] == {
        "embed": "os/embed",
        "rerank": "dotenv/rerank",
        "generate": "dotenv/gen",
    }

    monkeypatch.delenv("EMBED_MODEL", raising=False)
    with pytest.raises(ConfigError) as exc_info:
        load_config(cfg_path, env=load_env_settings(tmp_path / "none.env"))
    assert "models.embed" in str(exc_info.value)


def test_cli_init_idempotent_preserves_custom_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc1 = cli_main(["init", "--root", str(tmp_path), "--json"])
    out1 = json.loads(capsys.readouterr().out)
    assert rc1 == 0
    assert out1["data"]["files"]["configs/default.json"] == "created"

    custom_cfg = tmp_path / "configs/default.json"
    custom_cfg.write_text('{"custom": true}\n', encoding="utf-8")

    rc2 = cli_main(["init", "--root", str(tmp_path), "--json"])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 0
    assert out2["data"]["files"]["configs/default.json"] == "skipped"
    assert custom_cfg.read_text(encoding="utf-8") == '{"custom": true}\n'


def test_architecture_fitness_gates() -> None:
    assert check_repo(REPO_ROOT) == []
