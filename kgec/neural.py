"""Pinned MiniLM inference. No model download or remote code during scoring."""

from functools import lru_cache
from pathlib import Path

import numpy as np

from .util import KGECError, digest

MODEL = "Xenova/all-MiniLM-L6-v2"
REVISION = "751bff37182d3f1213fa05d7196b954e230abad9"
FILES = {
    "model.onnx": "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    "tokenizer.json": "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
}


def unit(values):
    v = np.asarray(values, dtype=np.float64)
    length = np.linalg.norm(v)
    if v.ndim != 1 or not np.isfinite(length) or length <= 0:
        raise KGECError("Invalid embedding")
    return v / length


def checked(folder, name):
    data = (Path(folder) / name).read_bytes()
    if digest(data) != FILES[name]:
        raise KGECError("Unexpected MiniLM file digest for " + name)
    return data


class Encoder:
    def __init__(self, folder):
        model = checked(folder, "model.onnx")
        tokenizer = checked(folder, "tokenizer.json")
        try:
            import onnxruntime as ort
            import tokenizers
        except ImportError as e:
            raise KGECError(
                "Install the neural extra with uv sync --locked --extra neural"
            ) from e
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            model, opts, providers=["CPUExecutionProvider"]
        )
        self.tokenizer = tokenizers.Tokenizer.from_str(tokenizer.decode())
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        self.identity = {
            "model": MODEL,
            "revision": REVISION,
            "sha256": FILES,
            "runtime": ort.__version__,
            "tokenizers": tokenizers.__version__,
            "pooling": "token-weighted mean of 254-token windows",
        }
        self.encode = lru_cache(maxsize=4096)(self._encode)

    def _encode(self, text):
        ids = self.tokenizer.encode(text, add_special_tokens=False).ids
        if not ids:
            raise KGECError("Empty embedding input")
        total = np.zeros(384, dtype=np.float64)
        # Run each window alone so dynamic quantization is independent of batch order.
        for pos in range(0, len(ids), 254):
            window = ids[pos : pos + 254]
            x = np.array([[101, *window, 102]], dtype=np.int64)
            output = self.session.run(
                ["last_hidden_state"],
                {
                    "input_ids": x,
                    "attention_mask": np.ones_like(x),
                    "token_type_ids": np.zeros_like(x),
                },
            )[0]
            total += output[0].mean(axis=0, dtype=np.float64) * len(window)
        return unit(total)


def download(folder, allowed=False):
    from urllib.request import urlopen

    from .util import atomic_write

    if allowed is not True:
        raise KGECError("Explicit model download permission required")
    base = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/"
    for name, expected in FILES.items():
        path = Path(folder) / name
        if path.exists():
            checked(folder, name)
            continue
        resource = "onnx/model_quantized.onnx" if name == "model.onnx" else name
        with urlopen(base + resource, timeout=90) as response:
            data = response.read(32000000)
        if digest(data) != expected:
            raise KGECError("Model download failed integrity check")
        atomic_write(path, data)
