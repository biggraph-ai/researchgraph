"""Interactive and file-based drafting share the same validation path."""

from pathlib import Path

from . import voice_cli
from .graph import Graph
from .util import KGECError, atomic_write, load, save
from .writing import Workspace


def register(sub):
    commands = sub.add_parser(
        "write", help="Draft one reviewed paragraph locally"
    ).add_subparsers(required=True)
    for action, help_text in (
        ("start", "Create an empty session and a private Markdown brief"),
        ("draft", "Save one author revision from a prompt or UTF-8 file"),
        ("feedback", "Compare the latest draft with the evidence and prior text"),
        ("lock", "Lock the latest author draft locally for independent measurement"),
        ("export", "Copy any draft to a fresh UTF-8 text file"),
        ("submit", "Prepare the latest checked draft for review"),
    ):
        q = commands.add_parser(action, help=help_text)
        q.set_defaults(cmd="write " + action, writing_action=action)
        q.add_argument("source")
        q.add_argument("graph")
        q.add_argument("snapshot")
        if action == "start":
            q.add_argument("--brief", required=True)
        else:
            q.add_argument("session")
        if action == "export":
            q.add_argument(
                "--revision", type=int, help="Revision number, defaults to latest"
            )
        if action == "draft":
            q.add_argument(
                "--text",
                help="UTF-8 file containing one paragraph. Omit for the prompt.",
            )
        q.add_argument("--author", required=True)
        q.add_argument("--outline")
        q.add_argument("--profile")
        q.add_argument("--memory")
        q.add_argument("--exclude-document")
        q.add_argument("--output", required=True)


def _read(args, w, session, limit):
    if args.text:
        with Path(args.text).open(encoding="utf-8") as f:
            return f.read(limit + 2).removesuffix("\n")
    w.validate(session)
    context = w.brief()
    if session["revisions"]:
        context += "\nLatest draft\n" + session["revisions"][-1]["text"]
    # Manuscript and profile text can contain terminal control sequences.
    print("".join(c if c.isprintable() or c == "\n" else " " for c in context))
    try:
        return input("Write one paragraph and press Enter to save this revision.\n> ")
    except EOFError:
        raise KGECError("No draft received") from None


def execute(args, settings):
    action = args.writing_action
    w = Workspace(
        Graph.read(args.graph),
        args.source,
        load(args.snapshot),
        args.author,
        outline=load(args.outline) if args.outline else None,
        profile=voice_cli.selected(args) if args.profile or args.memory else None,
        exclude_document=args.exclude_document,
        max_chars=settings.max_chars,
    )
    if action == "start":
        session = w.start()
        atomic_write(args.brief, w.brief())
        save(args.output, session)
        return "Ready to draft. Read the private brief first."
    session = load(args.session)
    if action == "draft":
        result = w.draft(session, _read(args, w, session, settings.max_chars))
        save(args.output, result)
        return f"Saved revision {len(result['revisions'])}. Run write feedback to check it."
    if action == "lock":
        from .external import manifest

        text = w.export(session)
        save(
            args.output,
            manifest(
                [(w.p["span"] or w.p["paragraph_id"], text)],
                "draft",
                session["source_sha256"],
                session["session_hash"],
            ),
        )
        return "Saved a private draft lock. No text transmitted."
    if action == "export":
        atomic_write(args.output, w.export(session, args.revision))
        return "Exported unapproved draft."
    if action == "feedback":
        atomic_write(args.output, w.feedback(session))
        return "Saved private feedback."
    if w.p["span"] and settings.max_spans < 1:
        raise KGECError("Patch budget is zero")
    save(args.output, w.submit(session))
    return "Pending review. No approval recorded."
