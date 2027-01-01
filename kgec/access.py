"""Two local roles. The protected account file is the verification trust root."""

import hashlib
import hmac
import os
import secrets
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path
from time import monotonic

from .technical import identity
from .util import KGECError, canonical, digest, load, save


def password_hash(value, salt):
    if not isinstance(value, str) or len(value) > 512:
        raise KGECError("Invalid password length")
    return hashlib.scrypt(
        value.encode(),
        salt=bytes.fromhex(salt),
        n=2**17,
        r=8,
        p=1,
        maxmem=192 * 1024**2,
    ).hex()


def create(path, author, first, specialist, second):
    if any(
        not identity(n) or n != n.strip() or not n.isprintable()
        for n in (author, specialist)
    ) or identity(author) == identity(specialist):
        raise KGECError("Two distinct account IDs required")
    if first == second or min(len(first.strip()), len(second.strip())) < 15:
        raise KGECError("Use different passwords of at least 15 characters")
    accounts = {}
    for role, name, password in [
        ("author", author, first),
        ("technical", specialist, second),
    ]:
        salt = secrets.token_hex(16)
        accounts[role] = {
            "id": name,
            "salt": salt,
            "hash": password_hash(password, salt),
        }
    save(
        path,
        {
            "schema": "KGEC-accounts-3.11",
            "key": secrets.token_hex(32),
            "accounts": accounts,
        },
    )


def provision(args):
    def ask(name):
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            try:
                value = getpass(f"Password for {name}: ")
                confirmation = getpass("Confirm password: ")
            except (EOFError, GetPassWarning) as e:
                raise KGECError("Use an interactive terminal for password entry") from e
        if value != confirmation:
            raise KGECError("Passwords differ")
        return value

    create(
        args.accounts,
        args.author,
        ask(args.author),
        args.specialist,
        ask(args.specialist),
    )


class Access:
    def __init__(self, path):
        path = Path(path)
        if path.is_symlink() or (os.name == "posix" and path.stat().st_mode & 0o077):
            raise KGECError("Require a private account file (mode 600)")
        self.path = path.resolve()
        data = load(path)
        self.key = bytes.fromhex(data["key"])
        self.accounts = data["accounts"]
        self.names = {
            role: self.accounts[role]["id"] for role in ("author", "technical")
        }
        if (
            data["schema"] != "KGEC-accounts-3.11"
            or len(self.key) != 32
            or len({identity(n) for n in self.names.values()}) != 2
        ):
            raise KGECError("Invalid account file")
        self.sessions = {}
        self.failures = []

    def login(self, name, password):
        now = monotonic()
        self.failures = [x for x in self.failures if now - x < 60]
        if len(self.failures) >= 5:
            raise KGECError("Login limit reached. Wait one minute.")
        role = next((r for r, n in self.names.items() if n == name), None)
        record = self.accounts[role or "author"]
        match = hmac.compare_digest(
            password_hash(password, record["salt"]), record["hash"]
        )
        if not match or not role:
            self.failures.append(now)
            raise KGECError("Invalid account or password")
        token = secrets.token_urlsafe(32)
        self.sessions[role] = (digest(token), now)
        return token

    def role(self, token):
        if isinstance(token, str):
            for role, (expected, start) in self.sessions.items():
                if (
                    hmac.compare_digest(expected, digest(token))
                    and monotonic() - start < 1800
                ):
                    return role
        raise KGECError("Sign in again. Session expired or invalid.")

    def logout(self, token):
        del self.sessions[self.role(token)]

    def tag(self, domain, message):
        return hmac.digest(
            self.key, canonical([domain, message]).encode(), "sha256"
        ).hex()

    def seal(self, folder, filename, rows):
        if {r["role"] for r in rows} != set(self.names) or any(
            r["reviewer"] != self.names[r["role"]] for r in rows
        ):
            raise KGECError("Unrecognized review account")
        record = {
            "schema": "KGEC-release-3.11",
            "accounts": self.names,
            "document": filename,
            "files": {
                n: digest((folder / n).read_bytes())
                for n in [filename, "plan.json", "reviews.json", "report.json"]
            },
        }
        save(
            folder / "release.json",
            {"record": record, "mac": self.tag("release", record)},
        )


def verify_release(folder, access):
    folder = Path(folder)
    path = folder / "release.json"
    if not path.is_file():
        raise KGECError("No authenticated release receipt")
    bundle = load(path)
    record = bundle["record"]
    if (
        not hmac.compare_digest(access.tag("release", record), bundle["mac"])
        or record["accounts"] != access.names
    ):
        raise KGECError("Invalid release receipt")
    for name, expected in record["files"].items():
        file = folder / name
        if (
            file.is_symlink()
            or not file.is_file()
            or digest(file.read_bytes()) != expected
        ):
            raise KGECError("Release artifact changed")
    return True
