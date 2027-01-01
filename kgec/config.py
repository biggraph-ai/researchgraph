"""Local limits. Upload consent is always a per-command flag."""

import os

from pydantic import Field

from .schemas import Strict, Text, check


class Settings(Strict):
    max_spans: int = Field(default=1000, ge=0)
    max_chars: int = Field(default=140000, gt=0, le=140000)
    font_dir: Text | None = None

    @classmethod
    def from_env(cls):
        data = {}
        for name in cls.model_fields:
            value = os.getenv("KGEC_" + name.upper())
            if value is not None:
                data[name] = value if name == "font_dir" else int(value)
        return cls(**check(cls, data))
