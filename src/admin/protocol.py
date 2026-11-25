"""Wire format shared by the admin client (GCS) and server (bottomside)."""

import json
import os

MAX_LINE = 4096        # largest request the server will read
MAX_RESPONSE = 65536   # largest response the client will read


def encode(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\n"


def decode(line: bytes) -> dict:
    """Parse one JSON-object line. Raises ValueError for anything else."""
    try:
        obj = json.loads(line.decode("utf-8"))
    except ValueError as exc:  # includes UnicodeDecodeError and JSONDecodeError
        raise ValueError("malformed message") from exc
    if not isinstance(obj, dict):
        raise ValueError("message must be a JSON object")
    return obj


def resolve_token(admin_cfg: dict) -> str:
    """The environment variable wins, so the real token never has to be committed."""
    return os.environ.get("ROV_ADMIN_TOKEN") or str(admin_cfg.get("token", ""))