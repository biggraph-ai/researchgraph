"""Set up and start the KGEC paper service. Works on Windows, macOS and Linux.

    python deploy/service.py init     make the secrets files and the generated keys
    python deploy/service.py check    name what is still missing, without showing any value
    python deploy/service.py run      start the service
"""

import argparse
import os
import re
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
SERVICE = "kgec-service.env"
RUNTIME = "kgec-runtime.env"
# Name of each generated value and its length in bytes.
GENERATED = {
    "BIGGRAPH_KGEC_SESSION_SECRET": 48,
    "BIGGRAPH_KGEC_SESSION_SECRET_REFRESH": 48,
    "BIGGRAPH_KGEC_CREDS_KEY": 32,
    "BIGGRAPH_KGEC_CREDS_KEY_IV": 16,
    "BIGGRAPH_KGEC_OIDC_SESSION_SECRET": 48,
}
OPTIONAL = {
    "PANGRAM_API_KEY",
    "BIGGRAPH_GOOGLE_AUTH_RELAY_ORIGIN",
    "BIGGRAPH_GOOGLE_AUTH_RELAY_SECRET",
    "BIGGRAPH_KGEC_AGENT_ID",
}
LINE = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def read(path):
    """Read KEY=value lines the way LibreChat does."""
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = LINE.match(line)
        if not m or line.lstrip().startswith("#"):
            continue
        quoted = re.match(r"([\"'])(.*)\1\s*(?:#.*)?$", m[2])
        # Like dotenv, an unquoted value ends at a "#".
        values[m[1]] = quoted[2] if quoted else m[2].split("#")[0].strip()
    return values


def write(value):
    return f"'{value}'" if re.search(r"[#\s]", value) and "'" not in value else value


def missing(value):
    return not value or "replace-" in value or "replace_" in value


def fill(path, values):
    """Set empty values in place, so comments and values already there are kept."""
    lines = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = LINE.match(line)
        if m and not line.lstrip().startswith("#") and missing(m[2].strip("'\"")):
            line = f"{m[1]}={write(values[m[1]])}" if m[1] in values else line
        lines.append(line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def init(folder, source=None, data=None):
    folder.mkdir(parents=True, exist_ok=True)
    for name in (SERVICE, RUNTIME):
        target = folder / name
        if not target.exists():
            template = HERE / "secrets" / (name + ".example")
            # Create it readable by this user only, before any secret is written.
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            target.write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    service, runtime = read(folder / SERVICE), read(folder / RUNTIME)
    keys = [v["KGEC_SERVICE_KEY"] for v in (service, runtime) if v.get("KGEC_SERVICE_KEY")]
    shared = keys[0] if keys else secrets.token_hex(32)
    fill(
        folder / SERVICE,
        {"KGEC_SERVICE_KEY": shared, "KGEC_DATA": str(data or folder / "papers")},
    )
    found = {}
    if source:
        for key, value in read(source).items():
            if missing(value):
                continue
            # Sign-in apps are shared. Session keys and webhook secrets never are.
            oidc = re.fullmatch(r"BIGGRAPH_\w+?(_OIDC_CLIENT_(?:ID|SECRET))", key)
            found["BIGGRAPH_KGEC" + oidc[1] if oidc else key] = value
    made = {key: secrets.token_hex(size) for key, size in GENERATED.items()}
    fill(folder / RUNTIME, {**found, **made, "KGEC_SERVICE_KEY": shared})


def problems(folder):
    """Return (what stops a start, what is switched off). Never includes a value."""
    stops, off = [], []
    files = {}
    for name in (SERVICE, RUNTIME):
        path = folder / name
        if not path.exists():
            stops.append(f"{name}: not there yet. Run init first")
            continue
        files[name] = values = read(path)
        for key in read(HERE / "secrets" / (name + ".example")):
            if missing(values.get(key)):
                (off if key in OPTIONAL else stops).append(f"{name}: {key} is empty")
    if len(files) == 2:
        keys = {v.get("KGEC_SERVICE_KEY") for v in files.values()}
        if len(keys) != 1:
            stops.append("KGEC_SERVICE_KEY differs between the two files")
    url = urlsplit(files.get(SERVICE, {}).get("KGEC_PUBLIC_URL", ""))
    if url.netloc and url.scheme != "https" and url.hostname not in {"127.0.0.1", "localhost"}:
        stops.append(f"{SERVICE}: KGEC_PUBLIC_URL must start with https://")
    return stops, off


def run(folder, port):
    stops, _ = problems(folder)
    stops = [s for s in stops if not s.startswith(RUNTIME)]
    if stops:
        sys.exit("KGEC did not start:\n  " + "\n  ".join(stops))
    values = read(folder / SERVICE)
    os.environ["KGEC_SERVICE_KEY"] = values["KGEC_SERVICE_KEY"]
    sys.argv = [
        "kgec-mcp",
        *("--data", values["KGEC_DATA"]),
        *("--port", str(port)),
        *("--public-url", values["KGEC_PUBLIC_URL"]),
    ]
    os.environ.pop("PANGRAM_API_KEY", None)
    if not missing(values.get("PANGRAM_API_KEY")):
        os.environ["PANGRAM_API_KEY"] = values["PANGRAM_API_KEY"]
        sys.argv.append("--allow-pangram-upload")
    from kgec.service import main as serve

    serve()


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=("init", "check", "run"))
    parser.add_argument(
        "--secrets",
        type=Path,
        default=HERE / "secrets",
        help="folder that holds the two files (default: deploy/secrets)",
    )
    parser.add_argument(
        "--from",
        dest="source",
        type=Path,
        help="init: env file of a running runtime, to copy shared values from",
    )
    parser.add_argument("--data", type=Path, help="init: folder for authors' papers")
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    folder = args.secrets.resolve()
    if args.command == "run":
        return run(folder, args.port)
    if args.command == "init":
        if args.source and not args.source.is_file():
            parser.error(f"--from: no file at {args.source}")
        init(folder, args.source, args.data)
        print(f"Secrets folder: {folder}")
    stops, off = problems(folder)
    for line in stops:
        print("MISSING ", line)
    for line in off:
        print("optional", line)
    if not stops:
        print("Ready: every required value is filled in. This does not test the keys.")
    return 1 if stops and args.command == "check" else 0


if __name__ == "__main__":
    sys.exit(main())
