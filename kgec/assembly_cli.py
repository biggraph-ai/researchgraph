"""Build and inspect a local, reviewable assembly."""

from . import assembly
from .graph import Graph
from .schemas import check_reviews
from .util import load, save


def register(sub):
    actions = sub.add_parser(
        "assembly", help="Combine submitted author paragraphs"
    ).add_subparsers(required=True)
    for action in ("build", "inspect"):
        q = actions.add_parser(action)
        q.set_defaults(cmd="assembly " + action, assembly_action=action)
        q.add_argument("source")
        q.add_argument("graph")
        q.add_argument("plan")
        if action == "build":
            q.add_argument(
                "--item",
                nargs=3,
                action="append",
                required=True,
                metavar=("SNAPSHOT", "SESSION", "SUBMISSION"),
            )
            q.add_argument("--outline")
            q.add_argument("--format", choices=["md", "txt", "tex", "docx", "pdf"])
        else:
            q.add_argument("--reviews", action="append")
            q.add_argument("--report", required=True)


def reviews(paths):
    return [row for path in paths or [] for row in check_reviews(load(path))]


def execute(args, settings):
    g = Graph.read(args.graph)
    if args.assembly_action == "build":
        items = [tuple(load(path) for path in group) for group in args.item]
        plan = assembly.build(
            g,
            args.source,
            items,
            outline=load(args.outline) if args.outline else None,
            fmt=args.format,
            max_chars=settings.max_chars,
            max_spans=settings.max_spans,
        )
        save(args.plan, plan)
        return f"Assembled {len(items)} paragraphs for review"
    report = assembly.inspect(
        g,
        args.source,
        load(args.plan),
        reviews(args.reviews),
        max_chars=settings.max_chars,
    )
    save(args.report, report)
    return report["status"] + " · technical status " + report["technical_status"]
