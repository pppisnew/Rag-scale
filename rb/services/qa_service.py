"""Persistent storage and CRUD helpers for user-editable QA documentation."""

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from rb.errors import StateConflictError, ValidationError

DEFAULT_CATEGORIES = ("环境与启动", "实验与运行", "指标与结论", "故障排查", "其他")
_QA_LOCK = threading.Lock()


def _qa_path(base: Path) -> Path:
    return base / "docs" / "qa.json"


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_items(base: Path) -> list[dict[str, str]]:
    path = _qa_path(base)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid QA store JSON: {exc}") from exc
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ValidationError("Invalid QA store format: 'items' must be a list")
    return [dict(item) for item in items if isinstance(item, dict)]


def _write_items(base: Path, items: list[dict[str, str]]) -> None:
    path = _qa_path(base)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    payload = json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n"
    tmp_path.write_text(payload, encoding="utf-8")
    tmp_path.replace(path)


def _normalize_fields(question: str, answer: str, category: str) -> tuple[str, str, str]:
    q = question.strip()
    a = answer.strip()
    c = category.strip() or "其他"
    if not q:
        raise ValidationError("问题不能为空")
    if not a:
        raise ValidationError("解决方法不能为空")
    return q, a, c


def list_qa(base: Path) -> dict[str, Any]:
    """List all persisted QA items alongside default category options."""
    return {"items": _read_items(base), "categories": list(DEFAULT_CATEGORIES)}


def create_qa(
    base: Path, *, question: str, answer: str, category: str = ""
) -> dict[str, str]:
    """Validate and prepend a new QA entry to docs/qa.json."""
    q, a, c = _normalize_fields(question, answer, category)
    now = _now_iso()
    item = {
        "id": f"qa_{uuid4().hex[:8]}",
        "question": q,
        "answer": a,
        "category": c,
        "created_at": now,
        "updated_at": now,
    }
    with _QA_LOCK:
        items = _read_items(base)
        items.insert(0, item)
        _write_items(base, items)
    return item


def update_qa(
    base: Path, qa_id: str, *, question: str, answer: str, category: str = ""
) -> dict[str, str]:
    """Update an existing QA entry by id in docs/qa.json."""
    q, a, c = _normalize_fields(question, answer, category)
    with _QA_LOCK:
        items = _read_items(base)
        for item in items:
            if item.get("id") == qa_id:
                item["question"] = q
                item["answer"] = a
                item["category"] = c
                item["updated_at"] = _now_iso()
                _write_items(base, items)
                return item
    raise StateConflictError(
        f"QA entry not found: {qa_id}", code="ERR_STATE_QA_NOT_FOUND"
    )


def delete_qa(base: Path, qa_id: str) -> dict[str, str]:
    """Delete an existing QA entry by id from docs/qa.json."""
    with _QA_LOCK:
        items = _read_items(base)
        remaining = [item for item in items if item.get("id") != qa_id]
        if len(remaining) == len(items):
            raise StateConflictError(
                f"QA entry not found: {qa_id}", code="ERR_STATE_QA_NOT_FOUND"
            )
        _write_items(base, remaining)
    return {"deleted": qa_id}
