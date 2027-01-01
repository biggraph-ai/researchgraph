from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
from datetime import UTC, datetime
from pathlib import Path


class KGECError(RuntimeError):
    """A fail-closed compiler error."""


class ContextBudget(KGECError):
    """One paragraph needs more context than the character limit allows."""


def digest(x: str | bytes) -> str:
    return hashlib.sha256(x.encode("utf-8") if isinstance(x, str) else x).hexdigest()


def canonical(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(x) -> str:
    return digest(canonical(x))


def load(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise KGECError("Duplicate JSON key")
        return obj

    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


def atomic_write(path, data: str | bytes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = data.encode("utf-8") if isinstance(data, str) else data
    fd, tmp = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save(path, obj):
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def now():
    return datetime.now(UTC).isoformat()


def compact(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).replace("\u00ad", "")


def normalize(s):
    return unicodedata.normalize("NFKC", s).replace("\u00ad", "")
