"""index — the store's derived read-side index: full-text and embeddings.

Which act this realizes: none.  The index is a derived file the door builds
out of the store and rebuilds whenever the store has changed; it decides
nothing, it holds no fact the store does not hold, and throwing it away costs
one rebuild.  Reading through it is still not an act (L4).  Where every fact
lives (L6) is unchanged: the statements live in the Dolt database, the index
is a view of their wording, kept beside it in `<store>/index.sqlite` and
outside git like the database itself.

What it holds, per statement of the store: the haystack `ask` searches (the
sentence and the labels of its terms), the light stems of that haystack, the
Beleg quotes apart, and one embedding vector of the haystack.  Two ways of
asking use it:

- lexical: the words of the question at a word start, over the same stems
  `ask` matches by hand (door/stem.py), through SQLite's FTS5, ranked by
  BM25 — the statement where the words weigh most stands first.  Any word
  suffices unless the question asks for all of them (`ask --and`), as in the
  plain ask.  The two
  fallbacks of the plain ask (a long word inside a closed compound, a head
  noun at the end of one) are kept: they follow the ranked hits, marked as
  they always were.
- semantic: the question embedded with the selected 1024-dimensional model
  (OpenAI text-embedding-3-large or local Ollama/Qwen3-Embedding 0.6B), nearest
  statements by cosine.  It finds what is said in other words, and it finds it without
  any word in common; a hit here is a hit by meaning, and the head line says
  its rank so that nobody mistakes it for a word match.
- hybrid: both, fused by reciprocal rank fusion (k = 60, as the Belegwerk
  fuses), so that a statement high on either list stands high.

Freshness: the index carries a fingerprint of everything it was built from
(id, status, haystack, quotes of every statement).  A read compares it with
the store just loaded and rebuilds when they differ — the FTS side at once,
the vectors only for haystacks it has never embedded, because a vector is
kept by the hash of its text and survives every rebuild.  So the store may be
written by any act at any time and no act has to know the index exists;
nothing in the write path touches the network.

Cost is a test (the Belegwerk's rule, adopted): every embedding call reports
its tokens and spend, and `index --status` says how many texts a refresh
would embed before it embeds them.  No dependency: SQLite's FTS5 is in the
standard library, the vectors are float32 blobs compared in Python — at the
store's size (hundreds of statements) that takes milliseconds — and the
selected provider is called over urllib. Local embedding uses only loopback,
without a key or remote fallback. OpenAI's API key comes from the environment
(OPENAI_API_KEY) or `<data>/credentials/openai.env`, never from the store.
Model-specific vector hashes keep the two providers separate in this derived
file; switching providers preserves the other model's cached vectors.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import local_embeddings, profile
from . import stem as stem_module
from .store import Statement, Store, StoreError

MODEL = "text-embedding-3-large"
DIMS = 1024
USD_PER_MILLION_TOKENS = 0.13
"""The model's list price, for the spend line; what the Belegwerk assumes too."""

MAX_BATCH = 256
"""Texts per embedding request; the endpoint's own ceiling is 2048."""

RRF_K = 60
"""Reciprocal rank fusion's constant, the Belegwerk's value."""

INDEX_FILE = "index.sqlite"
ENDPOINT = "https://api.openai.com/v1/embeddings"

Embedder = Callable[[list[str]], tuple[list[list[float]], int]]
"""texts -> (one vector per text, tokens the provider counted)."""


# --- the API key --------------------------------------------------------------


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def key_in(env_path: Path) -> str:
    """OPENAI_API_KEY=... out of an env file, or ''."""
    if not env_path.is_file():
        return ""
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        name, separator, value = raw.strip().partition("=")
        if separator and name.strip() == "OPENAI_API_KEY":
            key = value.strip().strip("\"'")
            if key:
                return key
    return ""


def api_key() -> str:
    """OPENAI_API_KEY from the environment, else `<data>/credentials/openai.env`.

    Application checkouts are never searched for credentials.
    """
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    credentials = profile.data_folder() / "credentials" / "openai.env"
    key = key_in(credentials)
    if key:
        return key
    raise StoreError(
        "no OpenAI API key for the embeddings: set OPENAI_API_KEY in the environment "
        f"or write OPENAI_API_KEY=... into {credentials}, or set features.embeddings = "
        f'"off" in {profile.profile_path()}'
    )


def require_embeddings() -> None:
    """Refuse what needs the embeddings when the profile switched them off."""
    try:
        if profile.embeddings() == "off":
            raise StoreError(
                f'the embeddings are off (features.embeddings = "off" in '
                f"{profile.profile_path()}): the meaning side is not offered. Ask by "
                "words (the default mode, or --mode lexical), or refresh the word side "
                "with `index --no-embed`"
            )
    except profile.ProfileError as error:
        raise StoreError(str(error)) from error


def openai_embedder(texts: list[str]) -> tuple[list[list[float]], int]:
    """One request to the embeddings endpoint, MODEL at DIMS dimensions."""
    body = json.dumps(
        {"model": MODEL, "input": texts, "dimensions": DIMS, "encoding_format": "float"}
    ).encode("utf-8")
    request = urllib.request.Request(
        ENDPOINT,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        raise StoreError(f"the embeddings endpoint answered {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise StoreError(f"the embeddings endpoint was not reachable: {error}") from error
    rows = sorted(payload["data"], key=lambda row: row["index"])
    vectors = [row["embedding"] for row in rows]
    if len(vectors) != len(texts) or any(len(v) != DIMS for v in vectors):
        raise StoreError("the embeddings endpoint returned the wrong number or size of vectors")
    return vectors, int(payload.get("usage", {}).get("total_tokens", 0))


# --- what is indexed ----------------------------------------------------------


def haystack(store: Store, statement: Statement) -> str:
    """The sentence and the labels of its terms — what `ask` searches."""
    parts = [statement.text]
    parts += [label for _, label in store.term_labels(statement)]
    return " ".join(part for part in parts if part)


def quotes_of(statement: Statement) -> str:
    return " ".join(
        beleg["quote"] for beleg in statement.belege if isinstance(beleg.get("quote"), str)
    )


def stems_of(text: str) -> str:
    """Every word of a text as its light stem, for the FTS column.

    A hyphenated compound yields its parts as well (stem.tokens), so either
    side is found at a word start, exactly as the plain ask finds it.
    """
    return " ".join(stem_module.stem(token) for token in stem_module.tokens(text))


def read_embedding_model() -> str:
    return local_embeddings.MODEL if profile.embeddings() == "ollama" else MODEL


def embed_selected_texts(texts: list[str], *, query: bool = False):
    require_embeddings()
    if profile.embeddings() == "ollama":
        return local_embeddings.embed_local_texts(texts, query=query)
    return openai_embedder(texts)


def read_embedding_spend(tokens: int) -> float:
    return 0.0 if profile.embeddings() == "ollama" else tokens * USD_PER_MILLION_TOKENS / 1_000_000


def text_hash(text: str) -> str:
    """The key a vector is kept under: model, dimensions and the text itself."""
    return hashlib.sha256(f"{read_embedding_model()}\n{DIMS}\n{text}".encode("utf-8")).hexdigest()


def fingerprint(store: Store) -> str:
    """What the index was built from: id, status, haystack, quotes of every statement."""
    digest = hashlib.sha256()
    for statement in sorted(store.statements, key=lambda s: s.id):
        for part in (statement.id, statement.status, haystack(store, statement), quotes_of(statement)):
            digest.update(part.encode("utf-8"))
            digest.update(b"\0")
        digest.update(b"\n")
    return digest.hexdigest()


# --- the file -----------------------------------------------------------------

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS statements (
    id        TEXT PRIMARY KEY,
    status    TEXT NOT NULL,
    haystack  TEXT NOT NULL,
    text_hash TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
    id UNINDEXED, stems, quotes, tokenize='unicode61'
);
CREATE TABLE IF NOT EXISTS vectors (
    text_hash TEXT PRIMARY KEY,
    model     TEXT NOT NULL,
    dims      INTEGER NOT NULL,
    vector    BLOB NOT NULL,
    tokens    INTEGER NOT NULL
);
"""


def index_path(root: Path) -> Path:
    return Path(root) / INDEX_FILE


def connect(root: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(index_path(root))
    connection.executescript(SCHEMA)
    return connection


def pack(vector: list[float]) -> bytes:
    values = array("f", vector)
    norm = sum(v * v for v in values) ** 0.5 or 1.0
    return array("f", (v / norm for v in values)).tobytes()


def unpack(blob: bytes) -> array:
    values = array("f")
    values.frombytes(blob)
    return values


@dataclass
class Refresh:
    """What one refresh did."""

    rebuilt: bool
    statements: int = 0
    embedded: int = 0
    reused: int = 0
    tokens: int = 0
    spend_usd: float = 0.0
    seconds: float = 0.0
    missing: int = 0
    """Texts still without a vector (a refresh without embedding leaves them)."""


def status(root: Path, store: Store) -> dict:
    """The index beside the store, without touching either."""
    path = index_path(root)
    model = read_embedding_model()
    wanted = {
        text_hash(haystack(store, statement)) for statement in store.statements
    }
    if not path.is_file():
        return {
            "path": str(path),
            "exists": False,
            "fresh": False,
            "statements": 0,
            "vectors": 0,
            "to_embed": len(wanted),
            "model": model,
            "provider": profile.embeddings(),
            "dims": DIMS,
        }
    connection = connect(root)
    try:
        meta = dict(connection.execute("SELECT key, value FROM meta"))
        have = {
            row[0]
            for row in connection.execute(
                "SELECT text_hash FROM vectors WHERE model = ? AND dims = ?", (model, DIMS)
            )
        }
        rows = connection.execute("SELECT COUNT(*) FROM statements").fetchone()[0]
    finally:
        connection.close()
    return {
        "path": str(path),
        "exists": True,
        "fresh": meta.get("fingerprint") == fingerprint(store) and meta.get("embedding_model", MODEL) == model,
        "built_at": meta.get("built_at"),
        "statements": rows,
        "vectors": len(have),
        "to_embed": len(wanted - have),
        "model": model,
        "provider": profile.embeddings(),
        "dims": DIMS,
        "bytes": path.stat().st_size,
        "tokens_paid": int(meta.get("tokens_paid", 0)),
        "local_input_tokens": int(meta.get("local_input_tokens", 0)),
        "spend_usd": float(meta.get("spend_usd", 0.0)),
    }


def refresh(
    root: Path,
    store: Store,
    embed: bool = True,
    embedder: Embedder | None = None,
    force: bool = False,
    progress: Callable[[str], None] | None = None,
) -> Refresh:
    """Bring the index level with the store: FTS rows always, vectors when `embed`.

    Idempotent and cheap when nothing changed: the fingerprint says so and
    the function returns without writing.  With `embed`, every haystack that
    has no vector yet is embedded, in batches, and each batch is committed
    before the next is requested, so an interrupted refresh loses one batch
    at most and the next refresh starts where it stopped.
    """
    started = time.perf_counter()
    connection = connect(root)
    try:
        current = fingerprint(store)
        meta = dict(connection.execute("SELECT key, value FROM meta"))
        model = read_embedding_model()
        local = profile.embeddings() == "ollama"
        stale = force or meta.get("fingerprint") != current or meta.get("embedding_model", MODEL) != model
        report = Refresh(rebuilt=stale, statements=len(store.statements))
        if stale:
            with connection:
                connection.execute("DELETE FROM statements")
                connection.execute("DELETE FROM fts")
                for statement in store.statements:
                    text = haystack(store, statement)
                    connection.execute(
                        "INSERT INTO statements (id, status, haystack, text_hash) "
                        "VALUES (?, ?, ?, ?)",
                        (statement.id, statement.status, text, text_hash(text)),
                    )
                    connection.execute(
                        "INSERT INTO fts (id, stems, quotes) VALUES (?, ?, ?)",
                        (statement.id, stems_of(text), stems_of(quotes_of(statement))),
                    )
                connection.execute(
                    "DELETE FROM vectors WHERE model = ? AND dims = ? "
                    "AND text_hash NOT IN (SELECT text_hash FROM statements)", (model, DIMS)
                )
                connection.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES ('fingerprint', ?)",
                    (current,),
                )
                connection.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES ('embedding_model', ?)",
                    (model,),
                )
                connection.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES ('built_at', ?)",
                    (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),),
                )
        pending = connection.execute(
            "SELECT DISTINCT s.text_hash, s.haystack FROM statements s "
            "LEFT JOIN vectors v ON v.text_hash = s.text_hash AND v.model = ? AND v.dims = ? "
            "WHERE v.text_hash IS NULL ORDER BY s.id",
            (model, DIMS),
        ).fetchall()
        report.reused = len(store.statements) - len(pending)
        if not embed or not pending:
            report.missing = len(pending)
            report.seconds = time.perf_counter() - started
            return report
        embedder = embedder or embed_selected_texts
        batch_size = local_embeddings.MAX_BATCH if local else MAX_BATCH
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            vectors, tokens = embedder([text for _, text in batch])
            if len(vectors) != len(batch):
                raise StoreError("the embedder returned a different number of vectors than texts")
            with connection:
                for (digest, _), vector in zip(batch, vectors):
                    connection.execute(
                        "INSERT OR REPLACE INTO vectors (text_hash, model, dims, vector, tokens) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (digest, model, DIMS, pack(vector), tokens // max(len(batch), 1)),
                    )
                token_key = "local_input_tokens" if local else "tokens_paid"
                paid = int(meta.get(token_key, 0)) + report.tokens + tokens
                connection.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    (token_key, str(paid)),
                )
                if not local:
                    connection.execute(
                        "INSERT OR REPLACE INTO meta (key, value) VALUES ('spend_usd', ?)",
                        (repr(paid * USD_PER_MILLION_TOKENS / 1_000_000),),
                    )
            report.embedded += len(batch)
            report.tokens += tokens
            if progress:
                progress(
                    f"embedded {report.embedded}/{len(pending)} · {report.tokens} tokens"
                )
        report.spend_usd = read_embedding_spend(report.tokens)
        report.seconds = time.perf_counter() - started
        return report
    finally:
        connection.close()


# --- the reads ----------------------------------------------------------------


@dataclass
class Ranked:
    """One statement as the index ranks it."""

    id: str
    score: float
    lexical_rank: int | None = None
    semantic_rank: int | None = None
    fallback: list[str] = field(default_factory=list)
    """Words found only inside a word (the plain ask's marked fallback)."""


@dataclass
class Answer:
    mode: str
    hits: list[Ranked]
    query_tokens: int = 0
    query_spend_usd: float = 0.0
    seconds: float = 0.0


def match_expression(
    words: list[str], quotes: bool, all_words: bool = True
) -> str | None:
    """The FTS5 query: every word's parts as prefix atoms over the stems.

    The parts of one word are AND-ed; the words are AND-ed with `all_words`
    and OR-ed without it.

    Each word is asked for as the plain ask asks: its leaf tokens (a hyphen
    splits a compound into parts), each stemmed, each at a word start.  The
    columns are named so that a word in a Beleg quote counts only with
    `quotes`; FTS5's syntax never sees the user's text, only quoted atoms.
    """
    columns = "{stems quotes}" if quotes else "stems"
    clauses = []
    for word in words:
        atoms = []
        for part in stem_module.leaf_tokens(word):
            needle = stem_module.stem(part).replace('"', '""')
            if needle:
                atoms.append(f'{columns} : "{needle}"*')
        if atoms:
            clauses.append("(" + " AND ".join(atoms) + ")")
    return (" AND " if all_words else " OR ").join(clauses) or None


def lexical(
    connection: sqlite3.Connection,
    words: list[str],
    allowed: set[str],
    quotes: bool,
    all_words: bool = True,
) -> list[tuple[str, float]]:
    """(id, bm25 score) for the statements carrying the words, best first.

    Every word with `all_words`, any word without it.
    """
    expression = match_expression(words, quotes, all_words)
    if expression is None:
        return []
    rows = connection.execute(
        "SELECT id, -bm25(fts) FROM fts WHERE fts MATCH ? ORDER BY bm25(fts), id",
        (expression,),
    ).fetchall()
    return [(sid, float(score)) for sid, score in rows if sid in allowed]


def semantic(
    connection: sqlite3.Connection, query_vectors: list[list[float]], allowed: set[str]
) -> list[tuple[str, float]]:
    """(id, score) over every allowed statement that has a vector, best first.

    One query vector: the score is the cosine.  Several are several phrasings
    of one question — the German and the English wording, say — and then
    each phrasing ranks the statements on its own and a statement stands by
    its best rank on any list, ties by the sum of its ranks: the first of
    every phrasing comes first, then the seconds, and so on.  Not the best
    cosine: the model scores a statement in the language of the question
    higher than one in the other language whatever they say, so the best
    cosine would hand the answer to the phrasing whose language the store
    speaks most.  And not reciprocal rank fusion as between words and
    meaning: that rewards standing on both lists, and a statement in one
    language stands well on one list only.  The score is 1/best rank.
    """
    rows = connection.execute(
        "SELECT s.id, v.vector FROM statements s JOIN vectors v ON v.text_hash = s.text_hash "
        "WHERE v.model = ? AND v.dims = ?",
        (read_embedding_model(), DIMS),
    ).fetchall()
    vectors = {sid: unpack(blob) for sid, blob in rows if sid in allowed}
    rankings: list[list[str]] = []
    cosines: list[dict[str, float]] = []
    for query_vector in query_vectors:
        needle = unpack(pack(query_vector))
        scored = {
            sid: float(sum(a * b for a, b in zip(needle, vector)))
            for sid, vector in vectors.items()
        }
        cosines.append(scored)
        rankings.append(sorted(scored, key=lambda sid: (-scored[sid], sid)))
    if len(rankings) == 1:
        return [(sid, cosines[0][sid]) for sid in rankings[0]]
    best: dict[str, int] = {}
    total: dict[str, int] = {}
    for ranking in rankings:
        for rank, sid in enumerate(ranking, 1):
            best[sid] = min(best.get(sid, rank), rank)
            total[sid] = total.get(sid, 0) + rank
    order = sorted(best, key=lambda sid: (best[sid], total[sid], sid))
    return [(sid, 1.0 / best[sid]) for sid in order]


def fuse(
    lexical_ids: list[str], semantic_ids: list[str]
) -> list[tuple[str, float, int | None, int | None]]:
    """Reciprocal rank fusion: a statement high on either list stands high."""
    lexical_rank = {sid: rank for rank, sid in enumerate(lexical_ids, 1)}
    semantic_rank = {sid: rank for rank, sid in enumerate(semantic_ids, 1)}
    fused = []
    for sid in set(lexical_rank) | set(semantic_rank):
        score = sum(
            1.0 / (RRF_K + rank)
            for rank in (lexical_rank.get(sid), semantic_rank.get(sid))
            if rank is not None
        )
        fused.append((sid, score, lexical_rank.get(sid), semantic_rank.get(sid)))
    fused.sort(key=lambda row: (-row[1], row[0]))
    return fused


def search(
    root: Path,
    store: Store,
    words: list[str],
    mode: str,
    allowed: list[Statement],
    limit: int | None,
    quotes: bool = False,
    embedder: Embedder | None = None,
    fallback: Callable[[Statement], dict[str, str | None]] | None = None,
    also: list[str] | None = None,
    all_words: bool = True,
) -> Answer:
    """The ranked answer of the index for `words`, out of `allowed` statements.

    `also` is further phrasings of the same question for the meaning side
    only: each is embedded with the words, each ranks the statements on its
    own, and a statement stands by its best rank (see `semantic`).  The word side
    stays on the words, so a lexical hit still means the words were found:
    every one with `all_words`, at least one without it.

    `fallback` is the plain ask's word matcher: with it, the lexical leg is
    completed by the statements the matcher finds and FTS does not (a long
    word inside a closed compound, a head noun at its end), after the ranked
    hits and in the order given, each marked with the words it rests on.
    """
    if mode not in ("lexical", "semantic", "hybrid"):
        raise StoreError("mode must be lexical, semantic or hybrid")
    started = time.perf_counter()
    if not index_path(root).is_file():
        raise StoreError("no index beside the store yet; run `aussagewerk index` first")
    allowed_ids = {statement.id for statement in allowed}
    answer = Answer(mode=mode, hits=[])
    connection = connect(root)
    try:
        meta = dict(connection.execute("SELECT key, value FROM meta"))
        if mode != "lexical" and meta.get("embedding_model", MODEL) != read_embedding_model():
            raise StoreError("index model differs from the selected provider; run `index` to refresh")
        lexical_hits: list[Ranked] = []
        if mode in ("lexical", "hybrid"):
            ranked = lexical(connection, words, allowed_ids, quotes, all_words)
            seen = {sid for sid, _ in ranked}
            lexical_hits = [Ranked(sid, score) for sid, score in ranked]
            if fallback is not None and words:
                for statement in allowed:
                    if statement.id in seen:
                        continue
                    kinds = fallback(statement)
                    join = all if all_words else any
                    if kinds and join(kind is not None for kind in kinds.values()):
                        lexical_hits.append(
                            Ranked(
                                statement.id,
                                0.0,
                                fallback=[w for w, k in kinds.items() if k == "substring"],
                            )
                        )
            for rank, hit in enumerate(lexical_hits, 1):
                hit.lexical_rank = rank
        semantic_hits: list[Ranked] = []
        if mode in ("semantic", "hybrid"):
            phrasings = [" ".join(words)] + [text for text in (also or []) if text.strip()]
            if embedder is None:
                vectors, tokens = embed_selected_texts(phrasings, query=True)
            else:
                vectors, tokens = embedder(phrasings)
            answer.query_tokens = tokens
            answer.query_spend_usd = read_embedding_spend(tokens)
            semantic_hits = [
                Ranked(sid, score, semantic_rank=rank)
                for rank, (sid, score) in enumerate(
                    semantic(connection, vectors, allowed_ids), 1
                )
            ]
        if mode == "lexical":
            hits = lexical_hits
        elif mode == "semantic":
            hits = semantic_hits
        else:
            by_id = {hit.id: hit for hit in lexical_hits}
            by_id.update({hit.id: hit for hit in semantic_hits if hit.id not in by_id})
            hits = []
            for sid, score, lrank, srank in fuse(
                [hit.id for hit in lexical_hits], [hit.id for hit in semantic_hits]
            ):
                hit = by_id[sid]
                hit.score, hit.lexical_rank, hit.semantic_rank = score, lrank, srank
                hits.append(hit)
        if limit is not None and limit >= 0:
            hits = hits[:limit]
        answer.hits = hits
        answer.seconds = time.perf_counter() - started
        return answer
    finally:
        connection.close()


# --- the command --------------------------------------------------------------

HELP = "build or refresh the derived search index beside the store"
DESCRIPTION = """\
Build the derived read-side index beside the store, or bring it level with
the store: the full-text side always, the embeddings for every statement
wording not embedded yet (--no-embed leaves those for later).  A refresh
with nothing to do changes nothing.  --status only reports: whether the
index is level with the store, how many statements and vectors it holds,
and how many wordings a refresh would send to the embedding model.

The act: none.  The index holds no fact the store does not hold; it is a
view of the store's wording that `ask --mode lexical|semantic|hybrid` reads
through, rebuilt from the store whenever the store changed.
"""


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "index",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--status", action="store_true", help="report, change nothing")
    parser.add_argument(
        "--no-embed", action="store_true", help="refresh the full-text side only"
    )
    parser.add_argument(
        "--force", action="store_true", help="rebuild the full-text side even if level"
    )
    parser.add_argument("--json", action="store_true", help="the report as JSON")
    parser.set_defaults(handler=run)


def render_status(report: dict) -> list[str]:
    if not report["exists"]:
        return [
            f"no index at {report['path']}",
            f"a build would embed {report['to_embed']} statement wordings "
            f"with {report['model']} ({report['dims']} dimensions)",
        ]
    return [
        f"index at {report['path']} · {report['bytes']} bytes · built {report['built_at']}",
        ("level with the store" if report["fresh"] else "STALE: the store changed since"),
        f"{report['statements']} statements · {report['vectors']} vectors "
        f"({report['model']}, {report['dims']} dimensions)",
        f"{report['to_embed']} wordings without a vector",
        f"paid so far: {report['tokens_paid']} tokens · ${report['spend_usd']:.4f}",
    ]


def run(args) -> int:
    from . import store as store_module

    root = args.store
    if not args.status and not args.no_embed:
        require_embeddings()
    store = store_module.load_store(root)
    if args.status:
        report = status(root, store)
        print(json.dumps(report, indent=2) if args.json else "\n".join(render_status(report)))
        return 0
    done = refresh(
        root,
        store,
        embed=not args.no_embed,
        force=args.force,
        progress=None if args.json else print,
    )
    if args.json:
        print(json.dumps(done.__dict__, indent=2))
        return 0
    print(
        ("rebuilt" if done.rebuilt else "level with the store")
        + f" · {done.statements} statements · {done.reused} wordings already embedded · "
        f"{done.embedded} embedded · {done.tokens} tokens · ${done.spend_usd:.4f} · "
        f"{done.seconds:.2f}s"
    )
    if done.missing:
        print(f"{done.missing} wordings still without a vector (--no-embed)")
    return 0
