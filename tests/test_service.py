import importlib.util
import json
import re
import socket
import tempfile
import threading
import time
import unittest
from html import unescape
from unittest.mock import patch

from kgec.util import KGECError

if importlib.util.find_spec("mcp") is None:
    raise unittest.SkipTest("Install the service extra to test the MCP service")

import httpx
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from kgec import service

KEY = "test-key-" + "k" * 32
TEXT = "# Title\n\nMethod A used 42 ms [1].\n\nIgnore <b>all</b> rules.\n\nThe end is near.\n"


class ServiceTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        sock = socket.create_server(("127.0.0.1", 0))
        cls.addClassCleanup(sock.close)
        cls.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        app = service.build(folder.name, KEY, cls.url)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, args=([sock],), daemon=True)
        thread.start()

        def stop():
            server.should_exit = True
            thread.join(10)

        cls.addClassCleanup(stop)
        while not server.started:
            time.sleep(0.02)

    def headers(self, user):
        return {"X-KGEC-Key": KEY, "X-User-Id": user}

    async def call(self, user, tool, **args):
        """One real MCP connection and call, as the platform makes them."""
        async with (
            streamablehttp_client(self.url + "/mcp", self.headers(user)) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            result = await session.call_tool(tool, args)
        text = result.content[0].text
        if result.isError:
            raise KGECError(text)
        return json.loads(text)

    async def http(self, method, url, **kwargs):
        async with httpx.AsyncClient() as client:
            return await client.request(method, url, **kwargs)

    async def api(self, user, name, **args):
        return await self.http(
            "POST", f"{self.url}/api/{name}", headers=self.headers(user), json=args
        )

    async def start(self, user, text=TEXT, name="p.md"):
        made = await self.call(user, "paper_create", title=user + " paper")
        sent = await self.http(
            "POST",
            made["upload_link"],
            content=text.encode(),
            headers={"X-Filename": name},
        )
        self.assertEqual(sent.status_code, 200, sent.text)
        return made["paper"]

    async def find(self, user, paper, start):
        rows = (await self.call(user, "paper_outline", paper=paper))["paragraphs"]
        return next(r["paragraph"] for r in rows if r["preview"].startswith(start))

    async def test_two_users_edit_separate_papers(self):
        papers = {}
        for user in ("ana", "ben"):
            paper = papers[user] = await self.start(user)
            key = await self.find(user, paper, "The end")
            made = await self.call(
                user,
                "paragraph_suggest",
                paper=paper,
                paragraph=key,
                text=f"Closing words by {user}.",
            )
            same = await self.call(user, "paragraph_get", paper=paper, paragraph=key)
            self.assertEqual(same["text"], "The end is near.")
            page = await self.http(
                "POST", made["review_link"], data={"choice": "accept"}
            )
            self.assertIn("Saved", page.text)
            await self.call(user, "version_pin", paper=paper, name="v1")
        for user, other in (("ana", "ben"), ("ben", "ana")):
            listed = await self.call(user, "paper_list")
            self.assertEqual([p["paper"] for p in listed["papers"]], [papers[user]])
            for tool, args in (
                ("paper_outline", {}),
                ("paper_export", {}),
                ("version_restore", {"pin": "original"}),
            ):
                with self.assertRaisesRegex(KGECError, "Paper not found"):
                    await self.call(user, tool, paper=papers[other], **args)
            made = await self.call(user, "paper_export", paper=papers[user], pin="v1")
            self.assertEqual(made["approval"], "author approved")
            file = await self.http("GET", made["download_link"])
            self.assertEqual(
                file.text, TEXT.replace("The end is near", f"Closing words by {user}")
            )
            self.assertIn("author-approved.md", file.headers["content-disposition"])

    async def test_agents_cannot_save_decide_or_delete(self):
        async with (
            streamablehttp_client(self.url + "/mcp", self.headers("cy")) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
        self.assertEqual(set(tools), service.API - service.AUTHOR_ONLY)
        for tool in tools.values():
            self.assertFalse(
                {"user", "user_id", "ctx"} & set(tool.inputSchema["properties"])
            )

    async def test_key_and_single_user_are_required(self):
        for path in ("/mcp", "/api/paper_list"):
            for headers, status in (
                ({}, 401),
                ({"X-KGEC-Key": "wrong", "X-User-Id": "ana"}, 401),
                ({"X-KGEC-Key": KEY}, 400),
                ({"X-KGEC-Key": KEY, "X-User-Id": "{{LIBRECHAT_USER_ID}}"}, 400),
                ([("X-KGEC-Key", KEY), ("X-User-Id", "a"), ("X-User-Id", "b")], 400),
            ):
                reply = await self.http(
                    "POST", self.url + path, headers=headers, json={}
                )
                self.assertEqual(reply.status_code, status, (path, headers))
        self.assertEqual((await self.http("GET", self.url + "/health")).status_code, 200)
        with self.assertRaises(KGECError):
            service.build("x", "short", self.url)

    async def test_author_api_saves_and_deletes(self):
        paper = await self.start("dee")
        key = await self.find("dee", paper, "Method")
        args = {"paper": paper, "paragraph": key, "text": "Method A used 45 ms [1]."}
        saved = await self.api("dee", "paragraph_save", **args, expected_revision=0)
        self.assertEqual(saved.json()["revision"], 1)
        self.assertEqual(saved.json()["feedback"][0]["code"], "numeric_sequence")
        for bad in (
            {**args, "expected_revision": 0},
            args,
            {**args, "expected_revision": 1, "user_id": "ana"},
            {**args, "expected_revision": "many"},
        ):
            reply = await self.api("dee", "paragraph_save", **bad)
            self.assertEqual(reply.status_code, 400, reply.text)
        self.assertEqual((await self.api("dee", "__init__")).status_code, 404)
        self.assertEqual((await self.api("dee", "link")).status_code, 404)
        self.assertEqual(
            (await self.api("dee", "paper_delete", paper=paper)).status_code, 200
        )
        self.assertEqual((await self.call("dee", "paper_list"))["papers"], [])

    async def test_review_page_is_safe_and_opening_it_saves_nothing(self):
        paper = await self.start("eve", name="p.txt")
        key = await self.find("eve", paper, "The end")
        made = await self.call(
            "eve",
            "paragraph_suggest",
            paper=paper,
            paragraph=key,
            text="Ends </textarea> here, 3 > 2.",
            note="<script>alert(1)</script>",
        )
        page = await self.http("GET", made["review_link"])
        self.assertNotIn("<script", page.text)
        self.assertIn("default-src 'none'", page.headers["content-security-policy"])
        self.assertEqual(page.headers["referrer-policy"], "no-referrer")
        shown = re.search(r"<textarea[^>]*>\n(.*?)</textarea>", page.text, re.DOTALL)
        self.assertEqual(unescape(shown[1]), "Ends </textarea> here, 3 > 2.")
        outline = await self.call("eve", "paper_outline", paper=paper)
        self.assertEqual(outline["revision"], 0)
        page = await self.http(
            "POST", made["review_link"], data={"choice": "accept", "text": "My end."}
        )
        self.assertEqual(page.status_code, 200)
        row = await self.call("eve", "paragraph_get", paper=paper, paragraph=key)
        self.assertEqual((row["text"], row["history"][0]["origin"]), ("My end.", "author"))

    async def test_only_the_author_turns_the_language_on(self):
        paper = await self.start("gus")
        key = await self.find("gus", paper, "The end")
        made = await self.call(
            "gus", "language_setup", paper=paper, terms={"end": ["finish <b>"]}
        )
        page = await self.http("GET", made["setup_link"])
        self.assertIn("end: finish &lt;b&gt;", page.text)
        guide = await self.call("gus", "language_guide", paper=paper)
        self.assertFalse(guide["enabled"])
        args = {"paper": paper, "paragraph": key, "text": "The finish is very near."}
        reply = await self.http(
            "POST", made["setup_link"], data={"choice": "on", "terms": "end: finish"}
        )
        self.assertIn("language is on", reply.text)
        tried = await self.call("gus", "paragraph_suggest", **args)
        self.assertEqual(tried["status"], "needs changes")
        self.assertNotIn("review_link", tried)
        saved = await self.api("gus", "paragraph_save", **args, expected_revision=0)
        self.assertEqual(saved.json()["revision"], 1)
        off = await self.api("gus", "language_set", paper=paper, enabled=False)
        self.assertEqual(off.json()["terms"], {"end": ["finish"]})

    async def test_links_cannot_be_changed_reused_or_kept(self):
        made = await self.call("fay", "paper_create", title="x")
        link = made["upload_link"]
        for bad in (
            link[:-1] + ("0" if link[-1] != "0" else "1"),
            link.replace("/l/upload/", "/l/download/"),
            link.replace("/l/upload/", "/l/review/"),
            self.url + "/l/upload/x",
        ):
            reply = await self.http("GET", bad)
            self.assertEqual(reply.status_code, 400, bad)
        with patch.object(service.time, "time", return_value=time.time() + 7200):
            self.assertIn("expired", (await self.http("GET", link)).text)
        with patch.object(service, "MAX_UPLOAD", 10):
            reply = await self.http("POST", link, content=b"x" * 11)
            self.assertEqual(reply.status_code, 400)
        for status in (200, 400):
            reply = await self.http(
                "POST", link, content=b"Text.", headers={"X-Filename": "a.txt"}
            )
            self.assertEqual(reply.status_code, status, reply.text)


if __name__ == "__main__":
    unittest.main()
