from __future__ import annotations
import hashlib, json, os, re, tempfile, unicodedata
from pathlib import Path
from datetime import datetime, timezone

class KGECError(RuntimeError):
    """A fail-closed compiler error."""

def digest(x: str | bytes) -> str:
    return hashlib.sha256(x.encode("utf-8") if isinstance(x, str) else x).hexdigest()

def canonical(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

def fingerprint(x) -> str:
    return digest(canonical(x))

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def atomic_write(path, data: str | bytes):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    data = data.encode("utf-8") if isinstance(data, str) else data
    fd, tmp = tempfile.mkstemp(prefix="."+path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def save(path, obj):
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=2))

def now():
    return datetime.now(timezone.utc).isoformat()

def compact(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).replace("\u00ad", "")

def normalize(s):
    return unicodedata.normalize("NFKC", s).replace("\u00ad", "")
