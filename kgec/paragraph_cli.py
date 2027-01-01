"""Paragraph commands share the main CLI's output transaction and local limits."""

import json

from . import subgraphs, voice_cli
from .graph import Graph
from .util import atomic_write, load, save


def register(sub):
    commands = sub.add_parser(
        "subgraph", help="Build and check paragraph snapshots"
    ).add_subparsers(required=True)
    for action in ("build", "inspect", "validate", "impact", "brief"):
        if action == "brief":
            q = sub.add_parser("brief", help="Write a validated Markdown writing brief")
            voice_cli.options(q)
        else:
            q = commands.add_parser(action)
            q.set_defaults(cmd="subgraph " + action)
        q.set_defaults(paragraph_action=action)
        if action != "inspect":
            q.add_argument("source")
            q.add_argument("graph")
            q.add_argument("--outline")
        if action == "build":
            q.add_argument("--paragraph", required=True)
            q.add_argument("--objective")
            q.add_argument("--preference", dest="preferences", action="append")
            q.add_argument("--previous")
        elif action == "impact":
            q.add_argument("snapshots", nargs="+")
        else:
            q.add_argument("snapshot")
        if action in {"build", "brief", "impact"}:
            q.add_argument("--output", required=True)


def execute(args, settings):
    action = args.paragraph_action
    if action == "inspect":
        summary = subgraphs.inspect(load(args.snapshot))
        return json.dumps(
            {"currentness": "UNCHECKED", **summary}, ensure_ascii=False, indent=2
        )
    g = Graph.read(args.graph)
    options = {
        "outline": load(args.outline) if args.outline else None,
        "max_chars": settings.max_chars,
    }
    if action == "build":
        p = subgraphs.build(
            g,
            args.source,
            args.paragraph,
            previous=load(args.previous) if args.previous else None,
            objective=args.objective,
            preferences=args.preferences,
            **options,
        )
        save(args.output, p)
        return f"{p['status']}  {p['paragraph_id']}  revision {p['revision']}"
    if action == "impact":
        report = subgraphs.impact(
            g, args.source, [load(path) for path in args.snapshots], **options
        )
        save(args.output, report)
        return f"{sum(r['status'] != 'READY_TO_DRAFT' for r in report)} of {len(report)} paragraphs need attention"
    p = load(args.snapshot)
    if action == "validate":
        subgraphs.validate(g, args.source, p, **options)
        return "READY_TO_DRAFT  " + p["version_hash"]
    atomic_write(
        args.output,
        subgraphs.brief(
            g,
            args.source,
            p,
            profile=voice_cli.selected(args),
            exclude_document=args.exclude_document,
            **options,
        ),
    )
