"""Stage beside each destination and publish without replacing existing files."""

import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .util import KGECError

# Ordered by publication. The document is the commit point for compilation.
OUTPUTS = {
    "reference-map": ("output",),
    "literature": ("output",),
    "model-fetch": (),
    "evidence": ("report",),
    "verify-evidence": (),
    "validation-report": ("report",),
    "accounts-init": ("accounts",),
    "verify-release": (),
    "pilot": ("report",),
    "assembly build": ("plan",),
    "assembly inspect": ("report",),
    "technical brief": ("output",),
    "technical inspect": ("output",),
    "technical decide": ("output",),
    "write export": ("output",),
    "write start": ("brief", "output"),
    "write draft": ("output",),
    "write feedback": ("output",),
    "write submit": ("output",),
    "voice retrieve": ("output",),
    "voice compare": ("output",),
    "voice evaluate": ("output",),
    "voice forget": ("output",),
    "voice delete": (),
    "bibliography": ("report",),
    "subgraph build": ("output",),
    "subgraph validate": (),
    "subgraph inspect": (),
    "subgraph impact": ("output",),
    "brief": ("output",),
    "extract": ("suggestions",),
    "query": ("report",),
    "conflicts": ("report",),
    "visualize": ("report",),
    "ingest": ("graph",),
    "review-annotations": ("approved",),
    "profile": ("profile",),
    "suggest-annotations": ("suggestions",),
    "plan": ("plan",),
    "review": ("reviews",),
    "compile": ("report", "output"),
    "lock": ("manifest",),
    "write lock": ("output",),
    "pangram-brief": ("output",),
    "pangram-check": (),
    "pangram-import": ("report",),
    "pangram": ("report",),
    "ratings": ("summary",),
    "learn": ("memory",),
    "mutations": ("report",),
    "blind": ("key", "pairs"),
    "compare": ("comparison",),
}


@contextmanager
def transaction(args):
    names = OUTPUTS[args.cmd]
    targets = {name: Path(getattr(args, name)) for name in names}
    paths = []
    for target in targets.values():
        resolved = target.resolve()
        if os.path.lexists(target) or any(
            resolved == p or resolved in p.parents or p in resolved.parents
            for p in paths
        ):
            raise KGECError(
                "Output exists or conflicts with another artifact. Choose fresh paths."
            )
        paths.append(resolved)
    with ExitStack() as stack:
        for name, target in targets.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            folder = stack.enter_context(
                TemporaryDirectory(prefix=".kgec-", dir=target.parent)
            )
            setattr(args, name, str(Path(folder) / target.name))
        yield
        published = []
        try:
            for name, target in targets.items():
                staged = Path(getattr(args, name))
                os.link(staged, target)
                published.append((staged, target))
        except BaseException:
            for staged, target in reversed(published):
                if target.exists() and target.samefile(staged):
                    target.unlink()
            raise
