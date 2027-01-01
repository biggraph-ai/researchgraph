"""Minimal local MCP stdio bridge pinned to one launch-time evaluation lock."""

import argparse
import json
import sys
from copy import copy

from . import __version__, external_cli
from .config import Settings
from .transactions import transaction
from .util import KGECError

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def error(request_id, code, message):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


class Bridge:
    def __init__(self, argv):
        parser = argparse.ArgumentParser(description=__doc__)
        external_cli.options(parser)
        self.args = parser.parse_args(argv)
        self.settings = Settings.from_env()
        self.state = "new"
        self.tools = {
            "pangram_preflight": "Check the configured lock locally and return only size and digest metadata."
        }
        if self.args.allow_pangram_upload and self.args.confirm_hash:
            self.tools["pangram_measure"] = (
                "Run the preauthorized Pangram task. May spend credits. The private report stays on disk."
            )

    def handle(self, msg):
        if (
            not isinstance(msg, dict)
            or msg.get("jsonrpc") != "2.0"
            or not isinstance(msg.get("method"), str)
        ):
            return error(None, -32600, "Invalid request")
        method = msg["method"]
        if "id" not in msg:
            if method == "notifications/initialized" and self.state == "initializing":
                self.state = "ready"
            return None
        rid = msg["id"]
        params = msg.get("params", {})
        if type(rid) not in (str, int) or not isinstance(params, dict):
            return error(None, -32600, "Invalid request")
        if method == "initialize" and self.state == "new":
            self.state = "initializing"
            version = params.get("protocolVersion")
            result = {
                "protocolVersion": version if version in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "kgec-pangram", "version": __version__},
            }
        elif method == "ping":
            result = {}
        elif self.state != "ready":
            return error(rid, -32002, "Initialize first")
        elif method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": name,
                        "description": description,
                        "inputSchema": {
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    }
                    for name, description in self.tools.items()
                ]
            }
        elif method == "tools/call":
            name = params.get("name")
            if (
                not isinstance(name, str)
                or name not in self.tools
                or params.get("arguments", {}) != {}
            ):
                return error(rid, -32602, "Unknown tool or unexpected arguments")
            args = copy(self.args)
            args.cmd = "pangram-check" if name == "pangram_preflight" else "pangram"
            try:
                with transaction(args):
                    message = external_cli.execute(args, self.settings)
                result = {"content": [{"type": "text", "text": message}]}
            except (OSError, KGECError, ValueError, TypeError, KeyError):
                result = {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": "Evaluation halted. Check the lock, permissions, limits and saved task locally.",
                        }
                    ],
                }
        else:
            return error(rid, -32601, "Unknown method")
        return {"jsonrpc": "2.0", "id": rid, "result": result}


def main():
    bridge = Bridge(sys.argv[1:])
    for line in sys.stdin:
        try:
            response = bridge.handle(json.loads(line))
        except (ValueError, RecursionError):
            response = error(None, -32700, "Invalid JSON")
        if response is not None:
            print(json.dumps(response, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
