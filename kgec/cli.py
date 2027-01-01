"""CLI: all external transmissions and final compilation are explicit."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import paragraph_cli, technical_cli, voice_cli, writing_cli
from .compiler import approvals_for, compile_document, plan, validate_plan
from .config import Settings
from .evaluate import blind_pairs, compare_measurements, mutations
from .graph import Graph, ingest, review_annotations, verify_source
from .ingestion import bibliography
from .pangram import Pangram, lock_text, review_queue
from .providers import CompatibleChat, Replay, suggest_annotations
from .research import conflicts, extract, query, visualization
from .schemas import check_plan, check_reviews
from .transactions import transaction
from .util import KGECError, digest, load, save
from .voice import build_profile, learn_preferences, rating_summary


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="kgec", description="Review-gated knowledge graph editing compiler"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    paragraph_cli.register(sub)
    voice_cli.register(sub)
    writing_cli.register(sub)
    technical_cli.register(sub)

    def cmd(n, *args):
        q = sub.add_parser(n)
        for a in args:
            q.add_argument(a)
        return q

    q = cmd("ingest", "source", "graph")
    q.add_argument("--annotations")
    q = cmd("review-annotations", "source", "draft", "approved")
    q.add_argument("--reviewer", required=True)
    q = cmd("profile", "corpus", "profile")
    q.add_argument("--author")
    q.add_argument("--rules")
    q.add_argument("--previous")
    q = cmd("suggest-annotations", "source", "suggestions")
    q.add_argument("--span", action="append", required=True)
    q.add_argument("--allow-model-upload", action="store_true")
    q = cmd("plan", "source", "graph", "plan")
    q.add_argument("--replay")
    q.add_argument("--model", action="store_true")
    voice_cli.options(q)
    q.add_argument("--allow-voice-upload", action="store_true")
    q.add_argument("--allow-model-upload", action="store_true")
    q.add_argument("--semantic-screen", action="store_true")
    q.add_argument("--max-spans", type=int, default=None)
    q = cmd("review", "plan", "reviews")
    q.add_argument("--role", choices=["author", "technical"], required=True)
    q.add_argument("--reviewer", required=True)
    q.add_argument("--span", action="append", required=True)
    q.add_argument("--decision", choices=["approve", "reject"], default="approve")
    q.add_argument("--preference")
    q.add_argument("--previous")
    q = cmd("compile", "source", "graph", "plan", "output")
    q.add_argument("--reviews")
    q.add_argument("--preview", action="store_true")
    q.add_argument("--report", required=True)
    q = cmd("lock", "source", "graph", "plan", "manifest")
    q.add_argument("--variant", choices=["source", "candidate"], required=True)
    q = cmd("pangram", "manifest", "report")
    q.add_argument("--allow-pangram-upload", action="store_true")
    q.add_argument("--model", default="default")
    cmd("ratings", "ratings", "summary")
    cmd("learn", "plan", "reviews", "memory").add_argument("--previous")
    cmd("bibliography", "source", "graph", "bib", "report")
    cmd("extract", "source", "suggestions")
    q = cmd("query", "source", "graph", "report")
    q.add_argument("--start")
    q.add_argument("--depth", type=int, default=1)
    q.add_argument("--kind")
    q.add_argument("--relation")
    cmd("conflicts", "source", "graph", "report")
    cmd("visualize", "source", "graph", "report")
    cmd("mutations", "report")
    cmd("blind", "graph", "plan", "pairs", "key")
    cmd(
        "compare",
        "source_report",
        "candidate_report",
        "source_manifest",
        "candidate_manifest",
        "comparison",
    )
    args = p.parse_args(argv)
    try:
        settings = Settings.from_env()
        with transaction(args):
            message = execute(args, settings)
        if message:
            print(message)
        return 0
    except (KGECError, OSError, ValueError, KeyError, TypeError) as e:
        print("KGEC halted:", e, file=sys.stderr)
        return 2


def execute(args, settings):
    if hasattr(args, "technical_action"):
        return technical_cli.execute(args, settings)
    if hasattr(args, "writing_action"):
        return writing_cli.execute(args, settings)
    if hasattr(args, "voice_action"):
        return voice_cli.execute(args, settings)
    if hasattr(args, "paragraph_action"):
        return paragraph_cli.execute(args, settings)
    if args.cmd == "bibliography":
        g = Graph.read(args.graph)
        verify_source(g, args.source)
        save(args.report, bibliography(g, args.bib))
    elif args.cmd == "extract":
        save(args.suggestions, extract(ingest(args.source)))
    elif args.cmd in {"query", "conflicts", "visualize"}:
        g = Graph.read(args.graph)
        verify_source(g, args.source)
        if args.cmd == "query":
            result = query(g, args.start, args.depth, args.kind, args.relation)
        elif args.cmd == "conflicts":
            result = {"graph_sha256": g.hash, "conflicts": conflicts(g)}
        else:
            result = visualization(g)
        save(args.report, result)
    elif args.cmd == "review-annotations":
        save(
            args.approved,
            review_annotations(args.source, load(args.draft), args.reviewer),
        )
    elif args.cmd == "ingest":
        save(
            args.graph,
            ingest(
                args.source, load(args.annotations) if args.annotations else None
            ).raw,
        )
    elif args.cmd == "profile":
        save(
            args.profile,
            build_profile(
                load(args.corpus),
                author=args.author,
                rules=load(args.rules) if args.rules else None,
                previous=load(args.previous) if args.previous else None,
            ),
        )
    elif args.cmd == "suggest-annotations":
        save(
            args.suggestions,
            suggest_annotations(
                CompatibleChat.from_env(args.allow_model_upload),
                ingest(args.source),
                args.span,
            ),
        )
    elif args.cmd == "plan":
        if bool(args.replay) == bool(args.model):
            raise KGECError("Choose exactly one of --replay and --model")
        g = Graph.read(args.graph)
        provider = (
            Replay(load(args.replay))
            if args.replay
            else CompatibleChat.from_env(args.allow_model_upload)
        )
        reviewer = (
            CompatibleChat.from_env(args.allow_model_upload)
            if args.semantic_screen
            else None
        )
        profile = voice_cli.selected(args)
        if args.allow_voice_upload and not (
            args.model and args.allow_model_upload and profile
        ):
            raise KGECError(
                "Voice sharing requires a profile or memory and an authorized model"
            )
        data = plan(
            g,
            args.source,
            provider,
            profile,
            reviewer,
            settings.max_spans if args.max_spans is None else args.max_spans,
            settings.max_chars,
            allow_voice_upload=args.allow_voice_upload,
            exclude_document=args.exclude_document,
        )
        save(args.plan, data)
        return f"{len(data['patches'])} patches pending human review"
    elif args.cmd == "review":
        if args.role == "technical" and args.decision == "approve":
            raise KGECError(
                "Use technical inspect and technical decide to approve individual claims"
            )
        data = load(args.plan)
        existing = check_reviews(load(args.previous)) if args.previous else []
        records = approvals_for(
            data, args.reviewer, args.role, args.span, args.decision
        )
        if args.preference:
            if args.role != "author" or args.decision != "approve":
                raise KGECError("Only approved author feedback can be learned")
            if any(
                p["voice_measure"].get("author_id") not in (None, args.reviewer)
                for p in data["patches"]
                if p["span"] in args.span
            ):
                raise KGECError("Preference must come from the profile author")
            for r in records:
                r["preference"] = args.preference
        save(args.reviews, check_reviews(existing + records))
    elif args.cmd == "compile":
        result = compile_document(
            Graph.read(args.graph),
            args.source,
            load(args.plan),
            args.output,
            load(args.reviews) if args.reviews else [],
            args.preview,
            settings.font_dir,
            max_chars=settings.max_chars,
        )
        save(args.report, result)
        return result["status"] + " " + result["sha256"]
    elif args.cmd == "lock":
        g = Graph.read(args.graph)
        patches = validate_plan(g, args.source, load(args.plan))
        locked = lock_text(
            [
                (
                    s["id"],
                    patches[s["id"]]["text"]
                    if args.variant == "candidate" and s["id"] in patches
                    else s["text"],
                )
                for s in g.spans
            ]
        )
        locked.update(
            {"variant": args.variant, "source_sha256": g.raw["source_sha256"]}
        )
        save(args.manifest, locked)
    elif args.cmd == "pangram":
        if Path(args.report).exists():
            raise KGECError(
                "Measurement report exists; don't re-submit or overwrite locked evaluation"
            )
        locked = load(args.manifest)
        if digest(locked["text"]) != locked["text_sha256"]:
            raise KGECError("Locked input changed")
        r = Pangram(allowed=args.allow_pangram_upload, model=args.model).analyze(
            locked["text"]
        )
        save(
            args.report,
            {
                "measurement": r,
                "review_queue": review_queue(r, locked),
                "note": "External classification only; no automated rewrite or authorship inference.",
            },
        )
    elif args.cmd == "ratings":
        save(args.summary, rating_summary(load(args.ratings)))
    elif args.cmd == "learn":
        save(
            args.memory,
            learn_preferences(
                check_plan(load(args.plan)),
                check_reviews(load(args.reviews)),
                load(args.previous) if args.previous else [],
            ),
        )
    elif args.cmd == "mutations":
        save(args.report, mutations())
    elif args.cmd == "blind":
        pairs, key = blind_pairs(Graph.read(args.graph), check_plan(load(args.plan)))
        save(args.pairs, pairs)
        save(args.key, key)
    elif args.cmd == "compare":
        save(
            args.comparison,
            compare_measurements(
                load(args.source_report)["measurement"],
                load(args.candidate_report)["measurement"],
                load(args.source_manifest),
                load(args.candidate_manifest),
            ),
        )


if __name__ == "__main__":
    raise SystemExit(main())
