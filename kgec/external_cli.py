"""Local evaluation commands and shared CLI/MCP upload policy."""

import json

from . import external
from .util import atomic_write, load, save


def options(q):
    q.add_argument("manifest")
    q.add_argument("report")
    q.add_argument("--allow-pangram-upload", action="store_true")
    q.add_argument(
        "--confirm-hash", help="Exact manifest hash printed by pangram-check"
    )
    q.add_argument("--model", default="default")
    q.add_argument(
        "--resume", action="store_true", help="Poll only the task saved for this lock"
    )
    q.add_argument("--max-words", type=int, default=25000)
    q.add_argument("--min-balance-usd", default="0")
    q.add_argument("--max-polls", type=int, default=180)
    q.add_argument(
        "--timeout", type=int, default=180, help="Polling time budget in seconds"
    )


def register(sub):
    q = sub.add_parser(
        "pangram-brief", help="Render a verified evaluation report locally"
    )
    q.add_argument("manifest")
    q.add_argument("report")
    q.add_argument("output")
    options(
        sub.add_parser(
            "pangram", help="Submit one confirmed lock or resume its saved task"
        )
    )
    q = sub.add_parser(
        "pangram-check",
        help="Validate a private lock offline and print its size and hash",
    )
    q.add_argument("manifest")
    q.add_argument("--max-words", type=int, default=25000)
    q = sub.add_parser(
        "pangram-import", help="Verify a locally supplied Pangram response offline"
    )
    q.add_argument("manifest")
    q.add_argument("response")
    q.add_argument("report")
    q.add_argument("--model", default="default")
    q.add_argument("--task-id", required=True)


def execute(args, settings):
    if args.cmd == "pangram-brief":
        atomic_write(
            args.output, external.brief(load(args.manifest), load(args.report))
        )
        return "Saved external evaluation brief"
    if args.cmd == "pangram-check":
        return json.dumps(
            external.preflight(
                load(args.manifest),
                max_chars=settings.max_chars,
                max_words=args.max_words,
            )
        )
    if args.cmd == "pangram-import":
        result = external.import_result(
            load(args.manifest), load(args.response), args.task_id, args.model
        )
    else:
        result = external.measure(
            args.manifest,
            allowed=args.allow_pangram_upload,
            confirm=args.confirm_hash,
            max_chars=settings.max_chars,
            max_words=args.max_words,
            min_balance=args.min_balance_usd,
            model=args.model,
            max_polls=args.max_polls,
            timeout=args.timeout,
            resume=args.resume,
        )
    save(args.report, result)
    return f"Saved {result['origin']} evaluation · spans {len(result['paragraphs'])} · unmapped windows {len(result['unmapped_windows'])}"
