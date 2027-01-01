"""Read-only manuscript pilot with an ephemeral KEEP preview."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .compiler import compile_document, plan
from .graph import ingest, verify_source
from .providers import Replay
from .research import extract
from .util import KGECError, digest, save


def run(args, settings):
    src = Path(args.source)
    g = ingest(src)
    verify_source(g, src)
    proposals = extract(g)["annotations"]
    untouched = plan(
        g,
        src,
        Replay({"candidates": {}}),
        max_chars=settings.max_chars,
        max_spans=settings.max_spans,
    )
    if untouched["patches"]:
        raise KGECError("Pilot must retain every source block")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / ("preview" + src.suffix)
        result = compile_document(
            g,
            src,
            untouched,
            path,
            preview=True,
            font_dir=settings.font_dir,
            max_chars=settings.max_chars,
        )
        identical = digest(path.read_bytes()) == g.raw["source_sha256"]
        if not identical and src.suffix.lower() in {".txt", ".md", ".tex"}:
            raise KGECError("Unexpected source change during pilot")
    verify_source(g, src)
    data = {
        "schema": "KGEC-pilot-3.12",
        "status": "UNREVIEWED",
        "source_sha256": g.raw["source_sha256"],
        "format": src.suffix.lower(),
        "blocks": len(g.spans),
        "kinds": dict(Counter(s["kind"] for s in g.spans)),
        "nodes": len(g.nodes),
        "edges": len(g.raw["edges"]),
        "suggested_paragraphs": len(proposals),
        "suggested_claims": sum(len(x["claims"]) for x in proposals.values()),
        "next_step": "REVIEW_SUGGESTIONS"
        if proposals
        else "MANUAL_ANNOTATION_REQUIRED",
        "prose_without_suggestions": [
            s["id"]
            for s in g.spans
            if s["kind"] == "prose" and s["id"] not in proposals
        ],
        "by_category": dict(
            Counter(
                c.get("category", "measurement")
                for row in proposals.values()
                for c in row["claims"]
            )
        ),
        "author_validation": "PENDING",
        "approved_claims": 0,
        "edited_blocks": 0,
        "byte_identical": identical,
        "preview_sha256": result["sha256"],
    }
    save(args.report, data)
    return "Local pilot complete. No approvals, uploads or releases."
