"""Loopback-only interface for a single trusted local workstation."""

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from . import literature
from .access import Access, verify_release
from .annotation import Desk, verify_bundle
from .graph import Graph
from .studio import Studio
from .util import KGECError, digest, load

ASSETS = {
    "/": ("workspace.html", "text/html"),
    "/app.js": ("workspace.js", "text/javascript"),
    "/app.css": ("workspace.css", "text/css"),
}


def register(sub):
    annotate = sub.add_parser(
        "annotate", help="Review claims and evidence in a local browser"
    )
    literature.options(annotate)
    annotate.add_argument("source")
    annotate.add_argument("directory")
    annotate.add_argument("--accounts", required=True)
    annotate.add_argument("--port", default=0, type=int)
    p = sub.add_parser("workspace", help="Open a private local author workspace")
    for a in ("source", "graph", "directory"):
        p.add_argument(a)
    p.add_argument("--author", required=True)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--accounts")
    group.add_argument(
        "--demo-only", action="store_true", help="Explicit self-attested test mode"
    )
    p.add_argument("--profile")
    p.add_argument("--outline")
    p.add_argument("--format", choices=["md", "tex", "docx", "txt"])
    p.add_argument("--port", type=int, default=0)
    p.add_argument(
        "--allow-pangram",
        action="store_true",
        help="Enable individual upload confirmations",
    )


def execute(args, settings):
    if not 0 <= args.port <= 65535:
        raise KGECError("Invalid local port")
    access = Access(args.accounts) if args.accounts else None
    if args.cmd == "annotate":
        return serve(
            Desk(
                args.source,
                args.directory,
                access,
                settings.max_spans,
                settings.max_chars,
                **literature.configure(args),
            ),
            args.port,
        )
    if args.format and not args.outline:
        raise KGECError("Only outlines need a format")
    path = Path(args.graph)
    if path.is_dir() or (
        path.name == "graph.json" and (path.parent / "receipt.json").exists()
    ):
        if not access:
            raise KGECError("Authenticated annotation bundle requires accounts")
        graph = verify_bundle(
            path if path.is_dir() else path.parent, args.source, access
        )
    else:
        graph = Graph.read(path)
    app = Studio(
        args.source,
        graph,
        args.directory,
        args.author,
        outline=load(args.outline) if args.outline else None,
        fmt=args.format,
        profile=load(args.profile) if args.profile else None,
        settings=settings,
        access=access,
        allow_pangram=args.allow_pangram,
    )
    serve(app, args.port)


def serve(app, port):
    with server(app, port) as http:
        print("Private local workspace · Ctrl+C to stop", flush=True)
        print(http.origin + "/#" + http.token, flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


def server(app, port=0):
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.app = app
    http.guard = Lock()
    http.origin = f"http://127.0.0.1:{http.server_port}"
    http.token = secrets.token_urlsafe(32)
    return http


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def send(self, body, kind="application/json", code=200):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path not in ASSETS:
            return self.send(b"{}", code=404)
        name, kind = ASSETS[self.path]
        self.send(Path(__file__).with_name(name).read_bytes(), kind + "; charset=utf-8")

    def do_POST(self):
        h = self.server
        if (
            self.path != "/api"
            or "http://" + self.headers.get("Host", "") != h.origin
            or self.headers.get("Origin") != h.origin
            or self.headers.get("Content-Type") != "application/json"
            or not secrets.compare_digest(
                self.headers.get("Authorization", "").encode(),
                ("Bearer " + h.token).encode(),
            )
        ):
            return self.send(b"{}", code=403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 2000000:
                raise KGECError("Invalid request size")
            q = json.loads(self.rfile.read(n))
            app = h.app
            with h.guard:
                session = self.headers.get("X-KGEC-Session")
                if app.access:
                    if q["action"] == "login":
                        token = app.access.login(q["name"], q["password"])
                        return self.send(json.dumps({"session": token}).encode())
                    if q["action"] == "open" and not session:
                        return self.send(b'{"login":true}')
                    if q["action"] == "logout":
                        app.access.logout(session)
                        return self.send(b"{}")
                    if (
                        q["action"] == "download"
                        and app.access.role(session) != "author"
                    ):
                        raise KGECError("Only the author can download documents")
                if q["action"] == "download" and isinstance(app, Studio):
                    record = next(
                        (x for x in app.data["outputs"] if x["folder"] == q["folder"]),
                        None,
                    )
                    if not record:
                        raise KGECError("Unknown output")
                    folder = app.root / record["folder"]
                    if app.access and record["folder"].startswith("manuscript-"):
                        verify_release(folder, app.access)
                        if (
                            digest((folder / "release.json").read_bytes())
                            != record["receipt"]
                        ):
                            raise KGECError("Wrong release receipt")
                    body = (folder / record["file"]).read_bytes()
                    if digest(body) != record["sha256"]:
                        raise KGECError("Document changed")
                    return self.send(body, "application/octet-stream")
                if q["action"] == "open":
                    q = {"action": "view", "version": app.version, "key": app.keys[0]}
                result = app.run(q, session=session)
            self.send(json.dumps(result).encode())
        except KGECError as e:
            self.send(json.dumps({"error": str(e)}).encode(), code=400)
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            RecursionError,
        ):
            self.send(b'{"error":"Invalid request or paragraph selection"}', code=400)
        except OSError:
            self.send(b'{"error":"Check local files and connection"}', code=500)
