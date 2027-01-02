"""Pangram async REST transport and conservative window verification."""

from __future__ import annotations

import os
import re
import time
import unicodedata
from decimal import Decimal, InvalidOperation

from .providers import http_json
from .util import KGECError, digest, now

BASE = "https://text.external-api.pangram.com"
FRACTIONS = ("fraction_ai", "fraction_ai_assisted", "fraction_human")


class Pending(KGECError):
    """The task is still running when the polling budget ends."""


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", value
    ):
        raise KGECError("Invalid Pangram identifier")
    return value


def money(value):
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise KGECError("Invalid balance amount") from None
    if not amount.is_finite() or amount < 0:
        raise KGECError("Invalid or negative balance")
    return amount


class Pangram:
    def __init__(
        self,
        api_key=None,
        *,
        allowed=False,
        model="default",
        request=None,
        timeout=180,
        max_polls=180,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        if allowed is not True:
            raise KGECError("Explicit Pangram upload consent is required")
        self.key = api_key or os.environ.get("PANGRAM_API_KEY")
        if not self.key or not self.key.strip():
            raise KGECError("Set PANGRAM_API_KEY")
        if (
            type(max_polls) is not int
            or not 1 <= max_polls <= 600
            or type(timeout) not in (int, float)
            or not 0 < timeout <= 600
        ):
            raise KGECError("Invalid Pangram polling budget")
        self.model = identifier(model)
        self.request = request or http_json
        self.timeout = timeout
        self.max_polls = max_polls
        self.clock = clock
        self.sleep = sleep
        self.polls = 0

    def _call(self, path, payload=None, remaining=45):
        try:
            args = (
                BASE + path,
                "GET" if payload is None else "POST",
                {"x-api-key": self.key},
            )
            if payload is not None:
                args += (payload,)
            options = (
                {"timeout": min(45, remaining)} if self.request is http_json else {}
            )
            result = self.request(*args, **options)
        except (ValueError, OSError, TypeError, OverflowError):
            raise KGECError("Pangram transport failed. No automatic retry.") from None
        if not isinstance(result, dict):
            raise KGECError("Invalid Pangram response")
        return result

    def catalog(self):
        models = self._call("/models").get("models")
        if (
            not isinstance(models, list)
            or self.model not in models
            or self.model.startswith(("pangram-image", "pangram-video"))
        ):
            raise KGECError("Requested Pangram text model unavailable")

    def capabilities(self, minimum):
        self.catalog()
        limit = self._call("/limits")
        qps = limit.get("qps_limit")
        if "qps_limit" not in limit or (
            qps is not None
            and (type(qps) not in (int, float) or not 0 < qps < float("inf"))
        ):
            raise KGECError("Pangram inference capacity unavailable")
        available = money(self._call("/balance").get("available_balance_usd"))
        if available <= 0 or available < minimum:
            raise KGECError("Pangram balance below configured minimum")

    def submit(self, text):
        task = self._call(
            "/task", {"text": text, "model": self.model, "public_dashboard_link": False}
        )
        return identifier(task.get("task_id"))

    def poll(self, text, tid):
        deadline = self.clock() + self.timeout
        self.polls = 0
        while self.polls < self.max_polls:
            remaining = deadline - self.clock()
            if remaining <= 0:
                break
            self.polls += 1
            result = self._call("/task/" + identifier(tid), remaining=remaining)
            if result.get("task_id", tid) != tid:
                raise KGECError("Pangram task ID mismatch")
            stage = result.get("stage")
            if stage == "STAGE_SUCCESS":
                return validate(result, text, tid, self.model)
            if stage == "STAGE_FAILED":
                raise KGECError("Pangram task failed")
            if not isinstance(stage, str) or not stage.startswith("STAGE_"):
                raise KGECError("Invalid Pangram task stage")
            if self.polls < self.max_polls:
                self.sleep(min(1, max(0, deadline - self.clock())))
        raise Pending(
            "Pangram polling budget exhausted. Resume the saved task without resubmitting."
        )

    def analyze(self, text):
        """Compatibility entry point for a single in-memory task."""
        self.catalog()
        return self.poll(text, self.submit(text))


def _normalized(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def validate(r, text, tid, model):
    if not isinstance(r, dict) or r.get("stage") != "STAGE_SUCCESS":
        raise KGECError("Incomplete detector result")
    if r.get("task_id", tid) != tid:
        raise KGECError("Pangram task ID mismatch")
    if model != "default" and r.get("model", model) != model:
        raise KGECError("Pangram model selector mismatch")
    returned = r.get("text")
    if not isinstance(returned, str) or _normalized(returned) != _normalized(text):
        raise KGECError("Detector returned mismatched text")
    for k in FRACTIONS:
        v = r.get(k)
        if type(v) not in (int, float) or not 0 <= v <= 1:
            raise KGECError("Invalid detector fractions")
    if abs(sum(r[k] for k in FRACTIONS) - 1) > 0.03:
        raise KGECError("Inconsistent detector breakdown")
    windows = []
    if not isinstance(r.get("windows", []), list):
        raise KGECError("Invalid detector windows")
    for w in r.get("windows", []):
        if not isinstance(w, dict):
            raise KGECError("Invalid detector window")
        a, b = w.get("start_index"), w.get("end_index")
        valid = type(a) is int and type(b) is int and 0 <= a < b <= len(returned)
        exact = valid and text == returned and text[a:b] == w.get("text")
        label = w.get("label")
        confidence = w.get("confidence")
        if label is not None and (not isinstance(label, str) or len(label) > 80):
            raise KGECError("Invalid window label")
        if confidence not in ("High", "Medium", "Low", None):
            raise KGECError("Invalid window confidence")
        windows.append(
            {
                "start": a if valid else None,
                "end": b if valid else None,
                "label": label,
                "confidence": confidence,
                "offset_verified": exact,
                "window_sha256": digest(w["text"])
                if isinstance(w.get("text"), str)
                else None,
            }
        )
    return {
        "status": "measured",
        "task_id": identifier(tid),
        "model": identifier(model),
        "version": r.get("version"),
        "text_sha256": digest(text),
        "returned_sha256": digest(returned),
        "exact_text": text == returned,
        **{k: r[k] for k in FRACTIONS},
        "windows": windows,
        "timestamp": now(),
    }


def lock_text(spans):
    pieces = []
    offsets = []
    pos = 0
    for sid, t in spans:
        if pieces:
            pieces.append("\n\n")
            pos += 2
        offsets.append({"span": sid, "start": pos, "end": pos + len(t)})
        pieces.append(t)
        pos += len(t)
    text = "".join(pieces)
    return {"text": text, "text_sha256": digest(text), "offsets": offsets}


def review_queue(report, locked):
    if (
        report["text_sha256"] != locked["text_sha256"]
        or digest(locked["text"]) != locked["text_sha256"]
    ):
        raise KGECError("Mismatched locked detector input")
    result = []
    for i, w in enumerate(report["windows"]):
        if not w["offset_verified"]:
            continue
        ids = [
            s["span"]
            for s in locked["offsets"]
            if s["start"] < w["end"] and s["end"] > w["start"]
        ]
        if ids:
            result.append(
                {
                    "window": i,
                    "spans": ids,
                    "label": w["label"],
                    "confidence": w["confidence"],
                    "action": "independent review; no automatic rewrite or authorship inference",
                }
            )
    return result
