"""Parse and rebuild uploaded papers in a separate, limited process.

An upload is untrusted. A crash, a hang or a memory spike while reading one must not
take the service down, so the parent only exchanges JSON and bytes with this module.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from io import BytesIO
from pathlib import Path

from .util import KGECError

FORMATS = ("pdf", "docx", "tex", "md", "txt")
MAX_PAGES = 300
MAX_PARAGRAPHS = 5000
TIMEOUT = 60
MEMORY = 2_000_000_000
# Parsing is CPU-bound. More parallel workers would only slow every user down.
SLOTS = threading.BoundedSemaphore(4)
LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "\u00ad": ""}


def exports(fmt):
    """Formats an edited paper can leave in. A PDF is rebuilt as a new document."""
    return ("docx", "md", "tex", "txt") if fmt == "pdf" else (fmt,)


def one_line(text):
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text).split())


def _join_lines(text, compounds):
    """Undo PDF line wrapping. Keep a hyphen that the paper also uses within a line."""
    for old, new in LIGATURES.items():
        text = text.replace(old, new)

    def join(match):
        word = match[1] + "-" + match[2]
        return word if word.lower() in compounds else match[1] + match[2]

    text = re.sub(r"([^\W\d_]+)-\n([a-z]+)", join, text.strip())
    return one_line(text)


def _count_pages(data):
    import fitz

    try:
        with fitz.open(stream=data, filetype="pdf") as doc:
            return doc.page_count
    except (fitz.FileDataError, RuntimeError) as exc:
        raise KGECError("Invalid PDF") from exc


def parse(data, fmt):
    from .ingestion import inventory

    if fmt == "pdf" and _count_pages(data) > MAX_PAGES:
        raise KGECError(f"This PDF has more than {MAX_PAGES} pages")
    if fmt == "docx":
        from zipfile import BadZipFile, ZipFile

        try:
            with ZipFile(BytesIO(data)) as z:
                if any(n.startswith("_xmlsignatures/") for n in z.namelist()):
                    raise KGECError("A signed Word file cannot be edited")
        except BadZipFile as exc:
            raise KGECError("Cannot parse DOCX") from exc
    try:
        rows = inventory(data, fmt)
    except UnicodeDecodeError as exc:
        raise KGECError("Save this file as UTF-8 text and upload it again") from exc
    if fmt == "pdf":
        from .ingestion.repair import repair

        kept = []
        compounds = {
            m.lower()
            for row in rows
            for m in re.findall(r"[^\W\d_]+-[a-z]+", row["text"])
        }
        for row in repair(data, rows):
            text = row["text"].rstrip()
            for part in row.get("joined", ()):
                # Remember where the join is, at a word, so that it can be undone.
                done = _join_lines(text, compounds)
                text = text + "\n" + part.pop("text").strip()
                whole = _join_lines(text, compounds)
                part["at"] = len(done) if whole[len(done) :][:1] == " " else max(
                    0, whole.rfind(" ", 0, len(done))
                )
            row["text"] = _join_lines(text, compounds)
            if row["kind"] == "prose" and not re.search(r"[^\W\d_]{2}", row["text"]):
                row["kind"] = "protected"
            kept.append(row)
        rows = [row for row in kept if row["text"]]
    if not rows:
        raise KGECError("No text found. A scanned paper needs text recognition first.")
    if len(rows) > MAX_PARAGRAPHS:
        raise KGECError(f"This paper has more than {MAX_PARAGRAPHS} blocks")
    return rows


def _mismatch(block):
    return KGECError(
        f"The edit would change the document around {block['id']}. Keep it one "
        "paragraph, without blank lines or unfinished markup."
    )


def _apply(data, blocks, edits):
    """Splice edits into the source, then read the result back and compare each block."""
    from .ingestion import inventory
    from .ingestion.locks import literals

    fmt = blocks[0]["format"]
    if fmt == "docx":
        from .ingestion.word import locate, word_output

        for block in blocks:
            if block["id"] in edits:
                keep = literals(block)
                if locate(edits[block["id"]], keep) is None:
                    raise KGECError(
                        f"Keep the formatted words in {block['id']} once each, in order: "
                        + "; ".join(keep)
                    )
        patches = {k: {"text": v} for k, v in edits.items()}
        result = word_output(data, blocks, patches)
    else:
        text = data.decode("utf-8")
        for block in reversed(blocks):
            if block["id"] in edits:
                a, b = block["start"], block["end"]
                if text[a:b] != block["text"]:
                    raise KGECError("Text offset mismatch")
                text = text[:a] + edits[block["id"]] + text[b:]
        result = text.encode("utf-8")
    actual = inventory(result, fmt)
    for before, after in zip(blocks, actual):
        edited = before["id"] in edits
        # Citations and formatting may change inside an edited paragraph only.
        fields = ["kind", "native", "level", "keys"]
        fields += [] if edited else ["marks", "locked"]
        if after["text"] != edits.get(before["id"], before["text"]) or any(
            before.get(k) != after.get(k) for k in fields
        ):
            raise _mismatch(before)
    if len(actual) != len(blocks):
        raise _mismatch(blocks[min(len(actual), len(blocks)) - 1])
    return result


def _rebuild(blocks, edits, fmt):
    from .reconstruct import _latex, _markdown, _word

    rows = [
        (b["kind"] == "section", one_line(edits.get(b["id"], b["text"])))
        for b in blocks
        if b["kind"] != "page mark"
    ]
    if fmt == "txt":
        return ("\n\n".join(text for _, text in rows) + "\n").encode()
    return {"docx": _word, "md": _markdown, "tex": _latex}[fmt](rows)


def render(data, blocks, edits, fmt):
    source = blocks[0]["format"]
    if fmt not in exports(source):
        raise KGECError("Export this paper as " + " or ".join(exports(source)))
    edits = {b["id"]: edits[b["id"]] for b in blocks if b["id"] in edits}
    if source == "pdf":
        return _rebuild(blocks, edits, fmt)
    return _apply(data, blocks, edits)


def _limit():
    try:
        import resource
    except ImportError:  # Windows has no rlimits. The parent timeout still applies.
        return
    for name, value in (("RLIMIT_AS", MEMORY), ("RLIMIT_CPU", TIMEOUT)):
        hard = resource.getrlimit(getattr(resource, name))[1]
        if hard != resource.RLIM_INFINITY:
            value = min(value, hard)
        resource.setrlimit(getattr(resource, name), (value, hard))


def isolated(op, data, **args):
    """Run one operation in a worker that inherits no service secrets."""
    head = json.dumps({"op": op, **args}).encode()
    env = {
        k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LANG") if k in os.environ
    }
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent)
    with SLOTS, tempfile.TemporaryDirectory(prefix="kgec-") as folder:
        try:
            done = subprocess.run(
                [sys.executable, "-m", "kgec.paper_files"],
                input=len(head).to_bytes(8, "big") + head + data,
                capture_output=True,
                cwd=folder,
                env=env,
                timeout=TIMEOUT,
            )
        except subprocess.TimeoutExpired as exc:
            raise KGECError("This paper took too long to process") from exc
    if done.returncode or not done.stdout:
        raise KGECError("This paper could not be processed")
    kind, body = done.stdout[:1], done.stdout[1:]
    if kind == b"e":
        raise KGECError(body.decode())
    return json.loads(body) if kind == b"j" else body


def main():
    # MuPDF can print diagnostics. Keep them out of the reply.
    reply = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    _limit()
    raw = sys.stdin.buffer
    args = json.loads(raw.read(int.from_bytes(raw.read(8), "big")))
    data = raw.read()
    try:
        if args.pop("op") == "parse":
            out = b"j" + json.dumps(parse(data, **args)).encode()
        else:
            out = b"b" + render(data, **args)
    except KGECError as exc:
        out = b"e" + str(exc).encode()
    reply.write(out)
    reply.close()


if __name__ == "__main__":
    main()
