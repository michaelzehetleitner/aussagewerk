"""A store and a stand-in Belegwerk, for the tests of select and apply.

Not a test module (the discovery pattern is test*.py).  fixture_store.py
serves the read commands and is left alone; this one adds what a set and an
apply need and nothing else: records whose Belege carry their own locator,
one that resolves only through an evidence register, one that resolves
nowhere, a derived draw pool, an ingestion file for "the latest", and a
sitting whose rulings retire one id and return another.

The stand-in door answers `read` and `cite` the way the Belegwerk does, out
of a small table of documents, so a test can make a span disagree with its
recorded quote, a printed page disagree with the record, or a route be ocr —
the three things the verification exists to catch.
"""

from __future__ import annotations

import json
from pathlib import Path

import invented_profile  # noqa: F401  (no test reads its runner's profile)

# Enough of the real schema for the store's own integrity checker to run
# over this fixture: apply calls it after every write, and a fixture the
# checker cannot read would make that check untestable.
SCHEMA = {
    "schema_version": 2,
    "record_types": {
        "statement": {
            "file": "statements.jsonl",
            "vocab": {
                "status": {
                    "values": [
                        "proposed",
                        "attested",
                        "corrected",
                        "rejected",
                        "parked",
                        "conjectured",
                    ]
                },
                "kind": {
                    "values": [
                        "definition",
                        "classification",
                        "causal",
                        "probabilistic",
                        "condition",
                        "item",
                    ]
                },
                "composition": {"values": ["atomic", "compound"]},
                "relation_type": {"values": ["type_of", "part_of"]},
                "sign": {"values": ["+", "-", None]},
                "statement_link_type": {"values": ["supports", "qualifies", "contradicts"]},
            },
        },
        # The checker looks this file up whether or not it is there.
        "process_note": {
            "file": "checks/process_notes.jsonl",
            "vocab": {
                "kind": {"values": ["defect_class", "beleg_question", "tooling", "material"]},
                "status": {"values": ["proposed", "pursue", "parked", "dropped"]},
            },
        },
    },
}

# The documents the stand-in Belegwerk holds.  Offsets into `text` are what
# a Beleg points at; the quote a record recorded is checked against them.
DOCS = {
    "doc_one": {
        "text": (
            "Vorlauf, damit ein Fenster etwas zu zeigen hat. "
            "Im erfundenen Modell gibt der Sicherheits-Sollwert das Ausmaß der benötigten Sicherheit vor. "
            "Nachlauf, ebenso, damit der Kontext beidseitig steht."
        ),
        "printed_pages": ["419"],
        "route": "native",
        "pages": [3],
    },
    "doc_ocr": {
        "text": (
            "Ein zweites Dokument, diesmal über die OCR-Route eingelesen. "
            "Im erfundenen Modell kovariiert der Autonomieanspruch gegensinnig mit der Abhängigkeit. "
            "Und danach geht der Text noch eine Weile weiter."
        ),
        "printed_pages": ["471"],
        "route": "ocr",
        "pages": [0],
    },
    "doc_register": {
        "text": (
            "Anfang des Registerdokuments. "
            "Messwiederholung vermittelt ein Maß der Sicherheit. "
            "Ende des Registerdokuments."
        ),
        "printed_pages": ["185"],
        "route": "native",
        "pages": [1],
    },
}

QUOTE_ONE = "Im erfundenen Modell gibt der Sicherheits-Sollwert das Ausmaß der benötigten Sicherheit vor."
QUOTE_OCR = "Im erfundenen Modell kovariiert der Autonomieanspruch gegensinnig mit der Abhängigkeit."
QUOTE_REGISTER = "Messwiederholung vermittelt ein Maß der Sicherheit."


def _span(doc_id: str, quote: str) -> tuple[int, int]:
    text = DOCS[doc_id]["text"]
    start = text.index(quote)
    return start, start + len(quote)


def beleg(doc_id: str, quote: str, work: str, pages: list | None = None) -> dict:
    start, end = _span(doc_id, quote)
    return {
        "doc_id": doc_id,
        "text_start": start,
        "text_end": end,
        "quote": quote,
        "printed_pages": list(pages if pages is not None else DOCS[doc_id]["printed_pages"]),
        "work": work,
    }


def statement(
    rid: str,
    text: str,
    *,
    status: str = "proposed",
    belege: list | None = None,
    confidence: str | None = None,
    **extra,
) -> dict:
    record = {
        "id": rid,
        "text": text,
        "kind": "definition",
        "composition": "atomic",
        "status": status,
        "belege": belege if belege is not None else [],
        "origin": f"fixture {rid}",
    }
    if confidence:
        record["confidence"] = confidence
        record["confidence_basis"] = f"fixture basis for {confidence}"
    record.update(extra)
    return record


def _write_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def build(root: Path) -> Path:
    """Write the fixture store under `root` and return the store root."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "schema.json").write_text(
        json.dumps(SCHEMA, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    # statements.jsonl is the file the store's checker reads closely: numeric
    # ids, the vocabularies, and every evidence reference resolving.  It holds
    # one attested record here, and the inbox holds everything a set is drawn
    # from.
    _write_jsonl(
        root / "statements.jsonl",
        [
            statement(
                "S-1",
                "Eine bereits attestierte Aussage über Sicherheit.",
                status="attested",
                belege=[],
                no_support_found=True,
                terms=["T-1"],
            )
        ],
    )
    _write_jsonl(
        root / "terms.jsonl",
        [
            {
                "id": "T-1",
                "label": "Sicherheits-Sollwert",
                "label_alt": "security set point",
                "definition_beleg": None,
                "statements": ["S-1"],
                "note": None,
            }
        ],
    )

    # Eight proposed records with their own locators, across three
    # confidence levels, so a stratified draw has something to stratify.
    pool = []
    for number in range(1, 7):
        level = ("hoch", "mittel", "niedrig")[(number - 1) % 3]
        word = "Sicherheit" if number % 2 else "Abhängigkeit"
        doc, quote = ("doc_one", QUOTE_ONE) if number % 2 else ("doc_ocr", QUOTE_OCR)
        pool.append(
            statement(
                f"K-{number}",
                f"Aussage {number} über {word}.",
                belege=[beleg(doc, quote, f"Werk {number}")],
                confidence=level,
            )
        )
    # K-7 does not say the word; the term indexed on it does (as ask reads).
    pool.append(
        statement(
            "K-7",
            "Diese Aussage nennt das Wort nicht, ihr Term aber schon.",
            belege=[beleg("doc_one", QUOTE_ONE, "Werk 7")],
            confidence="hoch",
            terms=["T-1"],
        )
    )
    # K-8 is not proposed: a set serves the inbox only.
    pool.append(
        statement(
            "K-8",
            "Eine schon geparkte Aussage über Sicherheit.",
            status="parked",
            belege=[beleg("doc_one", QUOTE_ONE, "Werk 8")],
            confidence="hoch",
        )
    )
    _write_jsonl(root / "inbox" / "inbox_K.jsonl", pool)

    # A derived draw pool: the same ids again, under an underscore, plus one
    # id that lives nowhere else — a verdict on it has no home to land on.
    _write_jsonl(
        root / "inbox" / "_draw_pool.jsonl",
        [dict(record, confidence="hoch") for record in pool[:3]]
        + [statement("K-99", "Eine Aussage, die es nur im Ziehungs-Pool gibt.")],
    )

    # Q-1 resolves only through the evidence register it names; Q-2 names a
    # register this store does not have; Q-3 carries no Beleg at all.
    # The source note a Beleg of the extraction era points at: it is in the
    # store, and it is still no evidence register — a note carries no offsets
    # to check a span against.
    (root / "pending_ingestion").mkdir(parents=True, exist_ok=True)
    (root / "pending_ingestion" / "quellnotiz.md").write_text(
        "# Quellnotiz\n\nEine Notiz ohne Anhang B.\n", encoding="utf-8"
    )

    register_start, register_end = _span("doc_register", QUOTE_REGISTER)
    _write_jsonl(
        root / "evidence" / "register.jsonl",
        [
            {
                "id": "E01",
                "doc_id": "doc_register",
                "text_start": register_start,
                "text_end": register_end,
                "quote": QUOTE_REGISTER,
                "printed_pages": DOCS["doc_register"]["printed_pages"],
            }
        ],
    )
    _write_jsonl(
        root / "inbox" / "inbox_Q.jsonl",
        [
            statement(
                "Q-1",
                "Eine Aussage, deren Beleg im Register steht.",
                belege=[
                    {
                        "evidence_anchor": "E01",
                        "source": "evidence/register.jsonl",
                        "work": "Registerwerk",
                        "printed_pages": DOCS["doc_register"]["printed_pages"],
                    }
                ],
                confidence="mittel",
            ),
            statement(
                "Q-2",
                "Eine Aussage der Extraktionszeit, deren Beleg auf eine Notiz zeigt.",
                belege=[
                    {
                        "evidence_anchor": "E07",
                        "source": "pending_ingestion/quellnotiz.md",
                        "work": "Kraftfeld",
                        "printed_pages": ["709"],
                    }
                ],
                confidence="niedrig",
            ),
            statement("Q-3", "Eine Aussage ganz ohne Beleg.", belege=[]),
        ],
    )

    # The door's own ingestion: what "the latest" means once it exists.
    _write_jsonl(
        root / "inbox" / "ingest_R.jsonl",
        [
            statement(
                "R-1",
                "Frisch eingegangene Aussage über Sicherheit.",
                belege=[beleg("doc_one", QUOTE_ONE, "Werk R1")],
                confidence="hoch",
            ),
            statement(
                "R-2",
                "Zweite frisch eingegangene Aussage.",
                belege=[beleg("doc_ocr", QUOTE_OCR, "Werk R2")],
                confidence="mittel",
            ),
        ],
    )

    # One sitting: K-2 is decided and stays out of every later draw, K-3 was
    # skipped and comes back with a wider window.
    _write_jsonl(
        root / "checks" / "rulings_sitting_01.jsonl",
        [
            {
                "id": "K-2",
                "response": "ja",
                "note": None,
                "corrected_text": None,
                "relevance_override": None,
                "ts": "2026-08-31T11:20:03.246559Z",
            },
            {
                "id": "K-3",
                "response": "skip",
                "note": "Ich brauche mehr Kontext.",
                "corrected_text": None,
                "relevance_override": None,
                "ts": "2026-08-31T11:21:03.246559Z",
            },
        ],
    )
    return root


def drop_ingest(root: Path) -> Path:
    """Remove the ingestion file, so "the latest" falls back to mtime."""
    (Path(root) / "inbox" / "ingest_R.jsonl").unlink()
    return root


def add_duplicate_home(root: Path, rid: str = "K-1") -> Path:
    """A second home file claiming an id that already lives in one."""
    record = next(
        json.loads(line)
        for line in (Path(root) / "inbox" / "inbox_K.jsonl").read_text(
            encoding="utf-8"
        ).splitlines()
        if line.strip() and json.loads(line)["id"] == rid
    )
    _write_jsonl(Path(root) / "inbox" / "inbox_K2.jsonl", [record])
    return root


def write_rulings(root: Path, run: str, rulings: list) -> Path:
    """One sitting's rulings file, in the annotator's shape."""
    rows = []
    for ruling in rulings:
        row = {
            "id": ruling["id"],
            "response": ruling["response"],
            "note": ruling.get("note"),
            "grund": ruling.get("grund"),
            "corrected_text": ruling.get("corrected_text"),
            "relevance_override": ruling.get("relevance_override"),
            "ts": ruling.get("ts", "2026-09-01T09:00:00.000000Z"),
        }
        rows.append(row)
    path = Path(root) / "checks" / f"rulings_{run}.jsonl"
    _write_jsonl(path, rows)
    return path


class FakeDoor:
    """The Belegwerk's answers, without the Belegwerk.

    `read` and `cite` are answered out of DOCS.  The knobs are what the
    verification is supposed to catch: a cite that does not verify, a
    locator that is not exact or sits elsewhere, printed pages that
    disagree with the record.
    """

    def __init__(self, docs: dict | None = None, trace: str = "trace-fixture", **knobs):
        self.docs = docs if docs is not None else DOCS
        self.trace = trace
        self.knobs = knobs
        self.calls: list = []

    def call(self, tool: str, **args):
        self.calls.append((tool, dict(args)))
        if tool == "instructions":
            return {"section": "all", "text": "…", "trace_id": self.trace}
        doc = self.docs[args["doc_id"]]
        pages = self.knobs.get("printed_pages", doc["printed_pages"])
        if tool == "read":
            text = doc["text"]
            start, end = args["start"], args["end"]
            window = args.get("context_chars", 0)
            left = max(0, start - window)
            right = min(len(text), end + window)
            return {
                "doc_id": args["doc_id"],
                "text": text[left:right],
                "selection_text": text[start:end],
                "selection_start_in_text": start - left,
                "selection_end_in_text": end - left,
                "printed_pages": list(pages),
                "pages": list(doc["pages"]),
                "route": doc["route"],
            }
        if tool == "cite":
            text = doc["text"]
            start, end = args["expected_start"], args["expected_end"]
            found = text[start:end] == args["quote"]
            locator = {
                "text_start": self.knobs.get("locator_start", start),
                "text_end": self.knobs.get("locator_end", end),
                "printed_pages": list(pages),
                "exact": self.knobs.get("exact", True),
            }
            return {
                "found": self.knobs.get("found", found),
                "status": self.knobs.get("status", "verified" if found else "not_found"),
                "route": doc["route"],
                "locators": self.knobs.get("locators", [locator]),
            }
        raise AssertionError(f"the fixture door was asked for {tool!r}")
