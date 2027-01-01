"""Local author profile operations."""

from pathlib import Path

from . import voice
from .util import KGECError, load, save


def options(q):
    for key in ("profile", "memory", "author", "exclude-document"):
        q.add_argument("--" + key)


def selected(args):
    profile = (
        voice.validate_profile(load(args.profile), args.author) if args.profile else {}
    )
    if args.memory:
        memory = load(args.memory)
        voice.validate_memory(memory, args.author)
        profile = voice.attach_preferences(profile, memory)
    if args.author and not profile:
        raise KGECError("Select a profile or nonempty memory")
    return profile


def register(sub):
    commands = sub.add_parser(
        "voice", help="Use a local author profile"
    ).add_subparsers(required=True)
    for action in ("retrieve", "compare", "evaluate", "forget", "delete"):
        q = commands.add_parser(action)
        q.set_defaults(cmd="voice " + action, voice_action=action)
        q.add_argument("profile")
        q.add_argument("--author", required=action == "delete")
        if action == "delete":
            q.add_argument("--confirm-hash", required=True)
            continue
        if action in ("retrieve", "compare"):
            q.add_argument("--role", required=True)
        if action == "retrieve":
            q.add_argument("query")
            q.add_argument("--limit", type=int, default=3)
            q.add_argument("--exclude-document")
        if action == "compare":
            q.add_argument("before")
            q.add_argument("after")
        if action == "forget":
            q.add_argument("--document", action="append", required=True)
        q.add_argument("output")


def execute(args, settings):
    path = Path(args.profile)
    action = args.voice_action
    if action == "delete" and (path.is_symlink() or not path.is_file()):
        raise KGECError("Expected a regular profile file")
    p = voice.validate_profile(load(path), args.author)

    def read(filename):
        with Path(filename).open(encoding="utf-8") as f:
            text = f.read(settings.max_chars + 1)
        if not text.strip() or len(text) > settings.max_chars:
            raise KGECError("Empty or oversized input")
        return text

    if action == "delete":
        if p["profile_hash"] != args.confirm_hash:
            raise KGECError("Confirm the exact profile hash")
        path.unlink()
        return "Deleted the selected profile file only"
    if action == "forget":
        result = voice.forget(p, args.document)
    elif action == "evaluate":
        result = voice.evaluate_profile(p)
    elif action == "compare":
        result = voice.compare(p, args.role, read(args.before), read(args.after))
    else:
        result = {
            "profile_hash": p["profile_hash"],
            "role": args.role,
            "examples": voice.retrieve(
                p,
                args.role,
                read(args.query),
                limit=args.limit,
                exclude_document=args.exclude_document,
            ),
        }
    save(args.output, result)
