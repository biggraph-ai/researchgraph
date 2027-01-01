"""Optional author self-assessments. Never used for writing or release decisions."""

from pathlib import Path
from statistics import mean

from .util import KGECError, load, now


def rate(q, session):
    scores = {name: q.get(name) for name in ("voice", "fidelity")}
    if q.get("consent") is not True or any(
        type(n) is not int or not 1 <= n <= 5 for n in scores.values()
    ):
        raise KGECError("Consent and two ratings from 1 to 5 are required")
    return {
        **scores,
        "consent": True,
        "revision": session["revisions"][-1]["revision_hash"],
        "recorded": now(),
    }


def report(directory, access):
    root = Path(directory)
    versions = [int(p.stem) for p in root.glob("*.json") if p.stem.isdigit()]
    if not versions:
        raise KGECError("Choose an authenticated writing project")
    version = max(versions)
    record = load(root / f"{version:08d}.json")
    d = record["state"]
    if record.get("mac") != access.tag("checkpoint", [version, d]):
        raise KGECError("Invalid authenticated checkpoint")
    rows = []
    for key, item in d.get("ratings", {}).items():
        session = d["sessions"][key]
        if (
            item["consent"] is True
            and item["revision"] == session["revisions"][-1]["revision_hash"]
            and session["author_id"] == access.names["author"]
        ):
            rows.append(item)
    return {
        "schema": "KGEC-validation-3.12",
        "status": "SELF_REPORTED" if rows else "PENDING",
        "rated": len(rows),
        "checkpoint": version,
        **{
            field + "_mean": mean(r[field] for r in rows) if rows else None
            for field in ("voice", "fidelity")
        },
    }
