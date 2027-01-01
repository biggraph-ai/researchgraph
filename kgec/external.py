"""Locked Pangram evaluation. No generation, scoring policy or approval hooks."""

from pathlib import Path

from .evaluate import compare_measurements
from .external_models import ExternalReport, Lock, Measurement
from .pangram import (
    FRACTIONS,
    Pangram,
    identifier,
    lock_text,
    money,
    review_queue,
    validate,
)
from .schemas import check
from .util import KGECError, digest, fingerprint, load, now, save


def _seal(data, key):
    return {**data, key: fingerprint(data)}


def _verify(data, key):
    if not isinstance(data, dict) or data.get(key) != fingerprint(
        {k: v for k, v in data.items() if k != key}
    ):
        raise KGECError("Evaluation record changed")


def manifest(spans, variant, source_sha256, binding):
    data = {
        "schema": "KGEC-lock-3.8",
        "variant": variant,
        "source_sha256": source_sha256,
        "binding": binding,
        **lock_text(spans),
    }
    return verify_lock(_seal(data, "lock_hash"))


def verify_lock(m):
    check(Lock, m)
    _verify(m, "lock_hash")
    seen = set()
    pieces = []
    for row in m["offsets"]:
        sid = row["span"]
        part = m["text"][row["start"] : row["end"]]
        if sid in seen or not part.strip():
            raise KGECError("Duplicate or empty locked span")
        seen.add(sid)
        pieces.append((sid, part))
    if any(m[k] != v for k, v in lock_text(pieces).items()):
        raise KGECError("Invalid locked offsets or text")
    return m


def preflight(m, *, max_chars=140000, max_words=25000):
    verify_lock(m)
    chars = len(m["text"])
    words = len(m["text"].split())
    if (
        type(max_words) is not int
        or type(max_chars) is not int
        or chars > max_chars
        or words > max_words
    ):
        raise KGECError("Locked text exceeds upload budget. Select a smaller scope.")
    return {
        "variant": m["variant"],
        "lock_hash": m["lock_hash"],
        "characters": chars,
        "words": words,
        "spans": len(m["offsets"]),
    }


def report(m, result, mode, polls):
    verify_lock(m)
    check(Measurement, result)
    identifier(result["version"])
    identifier(result["model"])
    identifier(result["task_id"])
    if abs(sum(result[k] for k in FRACTIONS) - 1) > 0.03:
        raise KGECError("Invalid classifier breakdown")
    exact = result["returned_sha256"] == m["text_sha256"]
    if exact != result["exact_text"]:
        raise KGECError("Inconsistent normalization status")
    for w in result["windows"]:
        a, b = w["start"], w["end"]
        verified = (
            exact
            and a is not None
            and b is not None
            and 0 <= a < b <= len(m["text"])
            and digest(m["text"][a:b]) == w["window_sha256"]
        )
        if w["offset_verified"] != verified:
            raise KGECError("Invalid window binding")
    queue = review_queue(result, m)
    mapped = {row["window"] for row in queue}
    index = {s["span"]: [] for s in m["offsets"]}
    for row in queue:
        for sid in row["spans"]:
            index[sid].append(row["window"])
    paragraphs = [
        {
            **s,
            "text_sha256": digest(m["text"][s["start"] : s["end"]]),
            "windows": index[s["span"]],
        }
        for s in m["offsets"]
    ]
    data = {
        "schema": "KGEC-external-3.8",
        "origin": "imported" if mode == "import" else "pangram-rest",
        "lock_hash": m["lock_hash"],
        "measurement": result,
        "review_queue": queue,
        "paragraphs": paragraphs,
        "unmapped_windows": [
            i for i in range(len(result["windows"])) if i not in mapped
        ],
        "audit": {
            "mode": mode,
            "submissions": int(mode == "submit"),
            "consent": mode != "import",
            "polls": polls,
            "characters": len(m["text"]),
            "words": len(m["text"].split()),
        },
        "note": "External classification only. Overlapping windows are contextual observations. No authorship inference or automatic rewriting.",
    }
    return check(ExternalReport, _seal(data, "report_hash"))


def import_result(m, raw, task_id, model):
    verify_lock(m)
    return report(m, validate(raw, m["text"], task_id, model), "import", 0)


def measure(
    path,
    *,
    allowed=False,
    confirm=None,
    model="default",
    max_chars=140000,
    max_words=25000,
    min_balance="0",
    timeout=180,
    max_polls=180,
    resume=False,
    request=None,
    api_key=None,
):
    m = load(path)
    preflight(m, max_chars=max_chars, max_words=max_words)
    if allowed is not True or confirm != m["lock_hash"]:
        raise KGECError(
            "Explicit consent and exact lock hash required. Run pangram-check first."
        )
    minimum = money(min_balance)
    client = Pangram(
        api_key,
        allowed=allowed,
        model=model,
        timeout=timeout,
        max_polls=max_polls,
        request=request,
    )
    # Reservations outlive output rollback because a timed-out POST can be billable.
    folder = Path(path).parent / ".kgec-pangram"
    key = m["text_sha256"]
    reservation = folder / (key + ".reserved.json")
    receipt = folder / (key + ".task.json")
    binding = {"lock_hash": confirm, "model": model}
    if resume:
        if not receipt.is_file():
            raise KGECError("No saved Pangram task")
        task = load(receipt)
        _verify(task, "receipt_hash")
        if any(task[k] != v for k, v in binding.items()):
            raise KGECError("Pangram task belongs to another lock or model")
        tid = identifier(task["task_id"])
    else:
        if reservation.exists() or receipt.exists():
            raise KGECError(
                "Text already reserved. Use --resume with its original manifest or inspect the prior submission."
            )
        client.capabilities(minimum)
        save(reservation, {**binding, "created": now()})
        tid = client.submit(m["text"])
        save(
            receipt,
            _seal({**binding, "task_id": tid, "created": now()}, "receipt_hash"),
        )
    result = client.poll(m["text"], tid)
    return report(m, result, "resume" if resume else "submit", client.polls)


def verify_report(m, r):
    check(ExternalReport, r)
    if report(m, r["measurement"], r["audit"]["mode"], r["audit"]["polls"]) != r:
        raise KGECError("Changed report or wrong manifest")


def compare_reports(a, b, la, lb):
    for r, m in ((a, la), (b, lb)):
        verify_report(m, r)
    if (
        a["origin"] != b["origin"]
        or la["binding"] != lb["binding"]
        or [r["span"] for r in la["offsets"]] != [r["span"] for r in lb["offsets"]]
    ):
        raise KGECError("Different evaluation origin, plan or paragraph selection")
    source, candidate = a["measurement"], b["measurement"]
    summary = compare_measurements(source, candidate, la, lb)
    return {
        **summary,
        "origin": a["origin"],
        "exact_returned_text": [source["exact_text"], candidate["exact_text"]],
        "report_hashes": [a["report_hash"], b["report_hash"]],
        "fractions": {
            k: {
                "source": source[k],
                "candidate": candidate[k],
                "difference_percentage_points": 100 * (candidate[k] - source[k]),
            }
            for k in FRACTIONS
        },
        "paragraphs": [
            {
                "span": x["span"],
                "changed": x["text_sha256"] != y["text_sha256"],
                "source_windows": x["windows"],
                "candidate_windows": y["windows"],
            }
            for x, y in zip(a["paragraphs"], b["paragraphs"], strict=True)
        ],
    }


def brief(m, r):
    """Render local contextual measurements without reproducing manuscript text."""
    verify_report(m, r)
    data = r["measurement"]
    audit = r["audit"]
    lines = [
        "# External evaluation",
        "",
        f"{r['origin']} · {m['variant']} · {data['model']} · version {data['version']}",
        "",
        f"Words · {audit['words']}  /  Characters · {audit['characters']}  /  Spans · {len(r['paragraphs'])}",
        "",
        r["note"],
        "",
    ]
    if r["origin"] == "imported":
        lines.extend(
            [
                "Local import. Provider origin and task identity have not been independently verified.",
                "",
            ]
        )
    if not data["exact_text"]:
        lines.extend(
            [
                "The provider returned normalized text. All paragraph mappings have been withheld.",
                "",
            ]
        )
    lines.extend(
        [
            "## Whole submission",
            "",
            "| Classifier category | Fraction |",
            "| --- | ---: |",
        ]
    )
    for key, label in zip(FRACTIONS, ("AI", "AI-assisted", "Human"), strict=True):
        lines.append(f"| {label} | {data[key]:.2%} |")
    lines.extend(
        [
            "",
            "## Paragraph and source span coverage",
            "",
            f"Unmapped windows · {len(r['unmapped_windows'])}",
            "",
            "Window numbers start at zero. One window can cover multiple spans.",
            "",
        ]
    )
    for i, span in enumerate(r["paragraphs"], 1):
        lines.extend([f"### Span {i} · characters {span['start']}–{span['end']}", ""])
        rows = [span["span"]]
        for n in span["windows"]:
            w = data["windows"][n]
            rows.append(
                f"Window {n} · {w['start']}–{w['end']} · {w['label'] or 'Unlabeled'} · {w['confidence'] or 'Unknown'} confidence"
            )
        if not span["windows"]:
            rows.append("No verified window")
        lines.extend("    " + part for row in rows for part in row.splitlines())
        lines.append("")
    lines.extend(
        [
            "## Audit",
            "",
            f"Submissions · {audit['submissions']}  /  Polls · {audit['polls']}",
            "",
            f"Task · {data['task_id']}  /  Recorded · {data['timestamp']}",
            "",
            f"Lock SHA-256 · {r['lock_hash']}",
            "",
            f"Report SHA-256 · {r['report_hash']}",
            "",
        ]
    )
    return "\n".join(lines)
