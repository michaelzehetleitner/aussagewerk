"""The same loopback Ollama/Qwen protocol as Belegwerk, using only stdlib.

Kept in Aussagewerk so its CLI needs no Belegwerk Python environment. Documents
are embedded unchanged; only questions carry Qwen's retrieval instruction.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request

from . import profile
from .store import StoreError

MODEL = "qwen3-embedding:0.6b"
DIMS = 1024
DEFAULT_URL = "http://127.0.0.1:11434"
QUERY_INSTRUCTION = (
    "Given a search query, retrieve relevant passages that answer the query"
)
MAX_BATCH = 16


def read_ollama_url() -> str:
    settings = profile.given("embeddings", "ollama")
    if settings is not None and not isinstance(settings, dict):
        raise StoreError("embeddings.ollama must be a table")
    value = (settings or {}).get("url", DEFAULT_URL)
    if not isinstance(value, str):
        raise StoreError("embeddings.ollama.url must be http://127.0.0.1:<port>")
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError as error:
        raise StoreError("embeddings.ollama.url has an invalid host or port") from error
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or port is None
        or not 0 < port < 65536
    ):
        raise StoreError("embeddings.ollama.url must be http://127.0.0.1:<port>")
    return value.rstrip("/")


def validate_vectors(vectors, count: int) -> list[list[float]]:
    if not isinstance(vectors, list) or len(vectors) != count:
        raise StoreError("Ollama returned the wrong number of embeddings")
    result = []
    for vector in vectors:
        if not isinstance(vector, list) or len(vector) != DIMS:
            raise StoreError("Ollama embedding must contain exactly 1024 values")
        if not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            for v in vector
        ):
            raise StoreError(
                "Ollama embedding contains non-finite or non-numeric values"
            )
        norm = math.hypot(*vector)
        if not math.isfinite(norm) or norm == 0:
            raise StoreError("Ollama embedding must have a finite nonzero norm")
        result.append([v / norm for v in vector])
    return result


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def embed_local_texts(texts: list[str], *, query: bool = False):
    if not texts or any(
        not isinstance(text, str) or not text.strip() for text in texts
    ):
        raise StoreError("Ollama embedding input must be nonempty text")
    inputs = (
        [f"Instruct: {QUERY_INSTRUCTION}\nQuery: {text}" for text in texts]
        if query
        else texts
    )
    request = urllib.request.Request(
        read_ollama_url() + "/api/embed",
        data=json.dumps(
            {
                "model": MODEL,
                "input": inputs,
                "truncate": False,
                "keep_alive": "5m",
                "options": {"num_ctx": 4096, "num_batch": 512},
            }
        ).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirects()
    )
    try:
        with opener.open(request, timeout=30 if query else 120) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise StoreError(
                f"Ollama model unavailable; run ollama pull {MODEL}"
            ) from error
        raise StoreError(
            f"Ollama refused embedding input (HTTP {error.code}); no text was silently truncated"
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise StoreError(
            "Ollama is unavailable or timed out; lexical search remains available"
        ) from error
    except (ValueError, UnicodeError) as error:
        raise StoreError("Ollama returned an invalid embedding response") from error
    if not isinstance(payload, dict) or payload.get("model", MODEL) != MODEL:
        raise StoreError("Ollama returned an invalid response or a different model")
    vectors = validate_vectors(payload.get("embeddings"), len(texts))
    tokens = payload.get("prompt_eval_count", 0)
    if not isinstance(tokens, int) or isinstance(tokens, bool) or tokens < 0:
        raise StoreError("Ollama returned invalid input-token usage")
    return vectors, tokens
