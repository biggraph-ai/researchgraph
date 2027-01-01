"""Evidence inspection and explicit technical decisions. No network access."""

from pathlib import Path

from . import technical
from .graph import Graph
from .util import KGECError, atomic_write, load, save


def register(sub):
    actions = sub.add_parser(
        "technical", help="Inspect evidence and record independent technical findings"
    ).add_subparsers(required=True)
    for action in ("inspect", "brief", "decide"):
        q = actions.add_parser(action)
        q.set_defaults(cmd="technical " + action, technical_action=action)
        for name in ("source", "graph", "plan", "output"):
            q.add_argument(name)
        q.add_argument("--previous", help="Latest review list for this plan")
        if action == "decide":
            for field in ("span", "claim", "reviewer"):
                q.add_argument("--" + field, required=True)
            q.add_argument(
                "--decision", required=True, choices=["approve", "uncertain", "reject"]
            )
            for name, description in (
                ("reason", "Explain the decision"),
                ("quote", "Unique exact candidate passage, required to approve"),
            ):
                group = q.add_mutually_exclusive_group(required=name == "reason")
                group.add_argument("--" + name, help=description)
                group.add_argument(
                    "--" + name + "-file",
                    help=description + " using a private UTF-8 file",
                )
            q.add_argument(
                "--evidence",
                action="append",
                default=[],
                help="Linked evidence ID, repeat for each anchor",
            )
            q.add_argument(
                "--acknowledge",
                action="append",
                default=[],
                help="Finding code, repeat for each issue addressed",
            )


def _input(value, path, limit):
    if path is not None:
        with Path(path).open(encoding="utf-8") as f:
            value = f.read(limit + 2).removesuffix("\n")
    if value is not None and len(value) > limit:
        raise KGECError("Review input exceeds the character limit")
    return value


def execute(args, settings):
    context = (
        Graph.read(args.graph),
        args.source,
        load(args.plan),
        load(args.previous) if args.previous else [],
    )
    if args.technical_action in {"inspect", "brief"}:
        report = technical.assess(*context, max_chars=settings.max_chars)
        if args.technical_action == "brief":
            atomic_write(args.output, technical.brief(report))
        else:
            save(args.output, report)
        return "Technical review · " + report["status"]
    rows = technical.decide(
        *context,
        span=args.span,
        claim=args.claim,
        reviewer=args.reviewer,
        decision=args.decision,
        reason=_input(args.reason, args.reason_file, settings.max_chars),
        quote=_input(args.quote, args.quote_file, settings.max_chars),
        evidence=args.evidence,
        acknowledge=args.acknowledge,
        max_chars=settings.max_chars,
    )
    save(args.output, rows)
    return "Recorded claim decision · " + args.decision
