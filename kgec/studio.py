"""Local author project. Each change publishes a new private checkpoint."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import assembly, compiler, external, subgraphs, technical, validation
from .config import Settings
from .evidence import neighborhood
from .graph import verify_source
from .schemas import Outline, check
from .util import ContextBudget, KGECError, digest, fingerprint, load, save
from .writing import Workspace


class Studio:
    def __init__(
        self,
        source,
        g,
        root,
        author,
        *,
        outline=None,
        fmt=None,
        profile=None,
        settings=None,
        allow_pangram=False,
        access=None,
    ):
        self.src, self.g, self.root, self.author = Path(source), g, Path(root), author
        self.access = access
        if access:
            if (
                access.names["author"] != author
                or self.root.resolve() in access.path.parents
            ):
                raise KGECError(
                    "Match the account author and keep credentials outside the project"
                )
            if self.root.exists() and self.root.stat().st_mode & 0o077:
                raise KGECError("Require a private project directory (mode 700)")
        self.settings = settings or Settings()
        self.limit = self.settings.max_chars
        self.outline, self.profile, self.allow = outline, profile, allow_pangram
        verify_source(g, source)
        self.fmt = fmt or ("md" if outline else self.src.suffix[1:].lower())
        if outline is not None:
            check(Outline, outline)
            if self.fmt not in ("md", "txt", "tex", "docx"):
                raise KGECError("Invalid outline format")
        self.keys = (
            [p["id"] for p in outline["paragraphs"]]
            if outline is not None
            else [s["id"] for s in g.spans if s["policy"] == "EDIT_CANDIDATE"]
        )
        if not self.keys:
            raise KGECError("No reviewed editable paragraphs")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        binding = fingerprint(
            ["KGEC-studio-3.10", g.hash, author, outline, self.fmt, profile]
        )
        if access:
            binding = access.tag(
                "project", [binding, access.names, str(self.root.resolve())]
            )
        self.version = max(
            (int(p.stem) for p in self.root.glob("[0-9]*.json") if p.stem.isdigit()),
            default=0,
        )
        if not self.path(0).exists():
            if any(self.root.iterdir()):
                raise KGECError("Choose a new workspace folder")
            self.store(
                0,
                {
                    "binding": binding,
                    "sessions": {},
                    "submitted": {},
                    "kept": [],
                    "plan": None,
                    "rows": [],
                    "outputs": [],
                },
            )
        record = load(self.path(self.version))
        self.data = record["state"]
        if access and record.get("mac") != access.tag(
            "checkpoint", [self.version, self.data]
        ):
            raise KGECError("Invalid authenticated checkpoint")
        if record["hash"] != fingerprint(self.data) or self.data["binding"] != binding:
            raise KGECError("Changed checkpoint or different project inputs")
        for key, s in self.data["sessions"].items():
            self.writer(key).validate(s)
        if self.data["plan"]:
            rebuilt = deepcopy(self.data)
            self.assemble(rebuilt)
            if rebuilt != self.data:
                raise KGECError("Assembly no longer matches saved revisions")
            # Updated screening questions need a fresh answer from the specialist.
            self.data["rows"] = technical.current(
                g,
                self.src,
                self.data["plan"],
                self.data["rows"],
                max_chars=self.limit,
            )
        self.view(self.data, self.keys[0], *self.reader(self.keys[0]))

    def path(self, n):
        return self.root / f"{n:08d}.json"

    def store(self, n, data):
        try:
            record = {"state": data, "hash": fingerprint(data)}
            if self.access:
                record["mac"] = self.access.tag("checkpoint", [n, data])
            save(self.path(n), record)
        except FileExistsError:
            raise KGECError("Another workspace saved changes. Restart to reload.")

    def writer(self, key, *, inspect=False):
        """Inspection may show an oversized paragraph. Every edit keeps the limit."""
        if key not in self.keys:
            raise KGECError("Choose an editable paragraph")
        p = subgraphs.build(
            self.g,
            self.src,
            key,
            outline=self.outline,
            max_chars=None if inspect else self.limit,
        )
        return Workspace(
            self.g,
            self.src,
            p,
            self.author,
            outline=self.outline,
            profile=self.profile,
            max_chars=self.limit,
        )

    def reader(self, key):
        """A paragraph over its context budget must not close the whole project."""
        try:
            return self.writer(key), None
        except ContextBudget as e:
            return self.writer(key, inspect=True), str(e)

    def assemble(self, d):
        if set(d["sessions"]) - set(d["kept"]) != set(d["submitted"]):
            raise KGECError(
                "Submit each started draft or keep its original before assembling"
            )
        items = [
            (self.writer(k).p, d["sessions"][k], v) for k, v in d["submitted"].items()
        ]
        plan = assembly.build(
            self.g,
            self.src,
            items,
            outline=self.outline,
            fmt=self.fmt,
            max_chars=self.limit,
            max_spans=self.settings.max_spans,
        )
        active = {p["patch_hash"] for p in plan["patches"]}
        d["rows"] = [r for r in d["rows"] if r["patch_hash"] in active]
        d["plan"] = plan

    def publish(self, d, preview):
        label = "preview" if preview else "manuscript"
        folder = label + "-" + uuid4().hex[:12]
        with TemporaryDirectory(dir=self.root) as tmp:
            output = Path(tmp) / (label + "." + self.fmt)
            report = compiler.compile_document(
                self.g,
                self.src,
                d["plan"],
                output,
                d["rows"],
                preview=preview,
                font_dir=self.settings.font_dir,
                max_chars=self.limit,
            )
            if self.access:
                report["review_identity"] = "authenticated_local"
            for name, value in [
                ("report", report),
                ("plan", d["plan"]),
                ("reviews", d["rows"]),
            ]:
                save(Path(tmp) / (name + ".json"), value)
            if self.access and not preview:
                self.access.seal(Path(tmp), output.name, d["rows"])
            Path(tmp).rename(self.root / folder)
        d["outputs"].append(
            {
                "folder": folder,
                "file": output.name,
                "sha256": report["sha256"],
                "assembly": d["plan"]["assembly_hash"],
            }
        )
        if self.access and not preview:
            d["outputs"][-1]["receipt"] = digest(
                (self.root / folder / "release.json").read_bytes()
            )
        return folder

    def evaluate(self, w, s, action, q):
        m = external.manifest(
            [(w.p["span"] or w.p["paragraph_id"], w.export(s))],
            "draft",
            s["source_sha256"],
            s["session_hash"],
        )
        check = external.preflight(m, max_chars=self.limit)
        path = self.root / ("lock-" + m["lock_hash"] + ".json")
        report = path.with_suffix(".report.json")
        if action == "lock" and not path.exists():
            save(path, m)
        if not path.exists() or load(path) != m:
            raise KGECError("Lock the current revision first")
        if action in ("measure", "resume"):
            if not self.allow or q.get("confirm") != m["lock_hash"]:
                raise KGECError("Enable Pangram and confirm this lock")
            if not report.exists():
                result = external.measure(
                    path,
                    allowed=True,
                    confirm=m["lock_hash"],
                    max_chars=self.limit,
                    resume=action == "resume",
                )
                save(report, result)
        return {
            "lock": check,
            "evaluation": external.brief(m, load(report)) if report.exists() else None,
        }

    def run(self, q, *, session=None):
        role = None
        if self.access:
            role = self.access.role(session)
            if (role == "technical" and q["action"] not in ("view", "technical")) or (
                role == "author" and q["action"] == "technical"
            ):
                raise KGECError("Action unavailable for this role")
            if q["action"] in ("author", "technical"):
                if "reviewer" in q:
                    raise KGECError("Reviewer is determined by login")
                q = {**q, "reviewer": self.access.names[role]}
        if q["version"] != self.version or self.path(self.version + 1).exists():
            raise KGECError("Workspace changed. Reload before continuing.")
        key = q["key"]
        action = q["action"]
        w, blocked = self.reader(key)
        # Keeping the original must stay possible when a paragraph cannot be edited.
        if blocked and action in ("draft", "submit", "lock", "measure", "resume"):
            raise KGECError(blocked)
        d = deepcopy(self.data)
        s = d["sessions"].get(key)
        plan = d["plan"]
        extra = {}
        if action in ("draft", "submit") and key in d["kept"]:
            d["kept"].remove(key)
            d["plan"] = None
        if action == "rate" and s and role == "author":
            d.setdefault("ratings", {})[key] = validation.rate(q, s)
        elif action == "withdraw" and role == "author":
            d.get("ratings", {}).pop(key, None)
        elif action == "draft":
            d.get("ratings", {}).pop(key, None)
            d["sessions"][key] = w.draft(s or w.start(), q["text"])
            d["submitted"].pop(key, None)
            d["plan"] = None
        elif action == "keep" and s and self.outline is None:
            if key not in d["kept"]:
                d["kept"].append(key)
            d["submitted"].pop(key, None)
            d["plan"] = None
        elif action == "submit" and s:
            d["submitted"][key] = w.submit(s)
        elif action == "assemble":
            self.assemble(d)
        elif action in ("author", "technical") and plan:
            i = self.targets(plan).index(key)
            span = plan["patches"][i]["span"]
            if action == "author":
                if q["reviewer"] != self.author:
                    raise KGECError("Enter the project author ID")
                d["rows"] += compiler.approvals_for(plan, self.author, "author", [span])
            else:
                d["rows"] = technical.decide(
                    self.g,
                    self.src,
                    plan,
                    d["rows"],
                    span=span,
                    max_chars=self.limit,
                    **{
                        k: q[k]
                        for k in (
                            "claim",
                            "reviewer",
                            "reason",
                            "decision",
                            "quote",
                            "evidence",
                            "acknowledge",
                        )
                    },
                )
        elif action in ("release", "preview") and plan:
            extra["output"] = self.publish(d, action == "preview")
        elif action in ("lock", "measure", "resume") and s:
            extra = self.evaluate(w, s, action, q)
        elif action != "view":
            raise KGECError("Save, submit and assemble the paragraphs first")
        result = self.view(d, key, w, blocked)
        if role:
            result.update(role=role, account=self.access.names[role])
            if role == "author":
                result["rating"] = deepcopy(d.get("ratings", {}).get(key))
            if role == "technical":
                result.update(
                    revisions=[], feedback="", outputs=[], allow=False, profile=False
                )
        if d != self.data:
            self.store(self.version + 1, d)
            self.data = d
            self.version += 1
        return dict(result, version=self.version, **extra)

    def targets(self, plan):
        return (
            [i["paragraph_id"] for i in plan["items"]]
            if self.outline
            else [p["span"] for p in plan["patches"]]
        )

    def view(self, d, key, w, blocked=None):
        s = d["sessions"].get(key)
        plan = d["plan"]
        case = audit = None
        if plan:
            assessment = technical.assess(
                self.g, self.src, plan, d["rows"], max_chars=self.limit
            )
            audit = assembly.audit(self.g, plan, d["rows"], assessment)
            if key in self.targets(plan):
                case = assessment["patches"][self.targets(plan).index(key)]
        nav = []
        for i, k in enumerate(self.keys):
            text = (
                self.outline["paragraphs"][i]["objective"]
                if self.outline
                else self.g.nodes[k]["text"]
            )
            status = (
                "Submitted"
                if k in d["submitted"]
                else "Kept"
                if k in d["kept"]
                else "Draft"
                if k in d["sessions"]
                else "Planned"
                if self.outline
                else "Original"
            )
            nav.append({"key": k, "text": text, "status": status})
        return {
            "name": self.src.name,
            "author": self.author,
            "profile": bool(self.profile),
            "outline": bool(self.outline),
            "nav": nav,
            "key": key,
            "snapshot": {**w.p, "status": "REVIEW_REQUIRED"} if blocked else w.p,
            "neighborhood": neighborhood(self.g, w.p["claims"]),
            "feedback": blocked
            + " Reduce the linked evidence or dependencies, or keep this paragraph as it is."
            if blocked
            else (w.feedback(s) if s else w.brief())
            if w.p["status"] == "READY_TO_DRAFT"
            else "Resolve missing evidence or conflicts in the graph before drafting.",
            "revisions": s["revisions"] if s else [],
            "case": case,
            "audit": audit,
            "outputs": d["outputs"],
            "allow": self.allow,
            "fmt": self.fmt,
        }
