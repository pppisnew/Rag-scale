"""Tests for QA documentation service and HTTP endpoints."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from adapters.http.app import create_app


def test_qa_crud_and_persistence(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path, readonly=False))

    res0 = client.get("/api/v1/qa")
    assert res0.status_code == 200
    data0 = res0.json()["data"]
    assert data0["items"] == []
    assert "环境与启动" in data0["categories"]

    created = client.post(
        "/api/v1/qa",
        json={"question": "  为什么 S3 是 N/A？ ", "answer": "离线模式跳过重排。", "category": ""},
    )
    assert created.status_code == 201
    item = created.json()["data"]["item"]
    assert item["id"].startswith("qa_")
    assert item["question"] == "为什么 S3 是 N/A？"
    assert item["category"] == "其他"

    qa_file = tmp_path / "docs/qa.json"
    assert qa_file.is_file()
    stored = json.loads(qa_file.read_text(encoding="utf-8"))
    assert len(stored["items"]) == 1

    updated = client.put(
        f"/api/v1/qa/{item['id']}",
        json={"question": "S3 为何 N/A？", "answer": "请配置 API Key。", "category": "实验与运行"},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["item"]["category"] == "实验与运行"

    res1 = client.get("/api/v1/qa")
    assert res1.status_code == 200
    assert res1.json()["data"]["items"][0]["question"] == "S3 为何 N/A？"

    deleted = client.delete(f"/api/v1/qa/{item['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted"] == item["id"]
    assert client.get("/api/v1/qa").json()["data"]["items"] == []


def test_qa_validation_and_readonly_mode(tmp_path: Path) -> None:
    rw_client = TestClient(create_app(tmp_path, readonly=False))
    bad_post = rw_client.post(
        "/api/v1/qa", json={"question": "  ", "answer": "x", "category": "其他"}
    )
    assert bad_post.status_code == 400

    missing_put = rw_client.put(
        "/api/v1/qa/qa_missing",
        json={"question": "Q", "answer": "A", "category": "其他"},
    )
    assert missing_put.status_code == 404

    missing_del = rw_client.delete("/api/v1/qa/qa_missing")
    assert missing_del.status_code == 404

    ro_client = TestClient(create_app(tmp_path, readonly=True))
    assert ro_client.get("/api/v1/qa").status_code == 200
    assert ro_client.post("/api/v1/qa", json={"question": "Q", "answer": "A"}).status_code == 405
    assert (
        ro_client.put("/api/v1/qa/x", json={"question": "Q", "answer": "A"}).status_code
        in {404, 405}
    )
    assert ro_client.delete("/api/v1/qa/x").status_code in {404, 405}
