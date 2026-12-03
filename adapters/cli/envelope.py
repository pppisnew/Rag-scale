"""Standard JSON response envelope builder for headless CLI commands."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

SCHEMA_VERSION = "1.0"


def new_trace_id() -> str:
    """Create a compact UTC timestamped trace identifier."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return f"{stamp}_{uuid.uuid4().hex[:6]}"


def build_envelope(
    *,
    status: str,
    code: str,
    data: dict[str, Any],
    warnings: list[str] | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Construct the schema-versioned CLI JSON envelope."""
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "code": code,
        "data": data,
        "warnings": warnings or [],
        "trace_id": trace_id or new_trace_id(),
    }


def format_json(envelope: dict[str, Any]) -> str:
    """Serialize envelope as single JSON string."""
    return json.dumps(envelope, ensure_ascii=False, indent=2)
