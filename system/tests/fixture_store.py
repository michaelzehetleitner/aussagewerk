"""A small store on disk, for the door's tests.

Not a test module (the discovery pattern is test*.py).  It builds the shapes
the real store actually holds: a statements file, an inbox with a home file, a
derived draw pool under an underscore, a term-staging file, a term index, one
sitting's rulings file, and a negative-findings file with two record shapes.
"""

from __future__ import annotations

import json
from pathlib import Path

import invented_profile  # noqa: F401  (no test reads its runner's profile)

SCHEMA = {
    "schema_version": 2,
    "record_types": {
        "statement": {
            "file": "statements.jsonl",
            "vocab": {
                "status": {
                    "values": ["proposed", "attested", "corrected", "rejected", "parked"]
                }
            },
        }
    },
}

STATEMENTS = [
    {
        "id": "S-1",
        "text": "Im erfundenen Modell gibt der Sicherheits-Sollwert das Ausmaß der benötigten Sicherheit vor.",
        "kind": "definition",
        "composition": "atomic",
        "status": "attested",
        "status_note": "Invented owner review: accepted.",
        "terms": ["T-1", "T-2"],
        "belege": [
            {
                "evidence_id": "BC01",
                "source": "evidence/backward_conventionalism.md",
                "work": "invented_measurement_2026",
                "printed_pages": ["419", "420"],
            }
        ],
    },
    {
        "id": "S-2",
        "text": "Eine geparkte Aussage über die benötigte Sicherheit.",
        "kind": "classification",
        "composition": "atomic",
        "status": "parked",
        "relevance": "niedrig",
        "terms": ["T-2"],
        "belege": [],
    },
    {
        "id": "S-3",
        "text": "Eine verworfene Aussage über den Sollwert.",
        "kind": "causal",
        "composition": "atomic",
        "status": "rejected",
        "repair": "beleg",
        "belege": [],
    },
    {
        "id": "S-4",
        "text": "Owner vermutet einen Zusammenhang, für den noch kein Beleg gefunden ist.",
        "kind": "probabilistic",
        "composition": "atomic",
        "status": "conjectured",
        "no_support_found": True,
        "belege": [],
    },
    {
        "id": "S-5",
        "text": "Diese Aussage nennt das Wort nicht, ihr Term aber schon.",
        "kind": "definition",
        "composition": "atomic",
        "status": "proposed",
        "terms": ["T-1"],
        "belege": [],
    },
]

INBOX_X = [
    {
        "id": "X-1",
        "text": "Im erfundenen Modell kovariiert der Autonomieanspruch gegensinnig mit Abhängigkeit.",
        "kind": "causal",
        "composition": "atomic",
        "status": "proposed",
        "note": "cite()-verifiziert.",
        "belege": [
            {
                "doc_id": "zot_test",
                "text_start": 10,
                "text_end": 20,
                "quote": "A" * 260,
                "printed_pages": ["547"],
                "work": "Example (2016)",
            }
        ],
    },
    {
        "id": "X-2",
        "text": "Eine Aussage mit einem Beleg aus der Extraktionszeit.",
        "kind": "classification",
        "composition": "atomic",
        "status": "proposed",
        "belege": [
            {
                "evidence_anchor": "E13",
                "source": "pending_ingestion/anknuepfungspunkte.md",
                "work": "Kraftfeld",
                "printed_pages": ["709"],
            }
        ],
    },
]

# An underscore file is a derived draw pool: it copies home records, so every
# pooled id exists twice.  A home-file reader must not see it.
POOL = [dict(record, confidence="hoch") for record in INBOX_X]

# Staged terms: label_de and no text.  Not statements; the A-harvest wrote them.
INBOX_X_TERMS = [
    {
        "id": "X-T-1",
        "label_de": "Autonomieanspruch",
        "label_alt_de": "claim to autonomy",
        "definition_beleg": None,
        "statements": ["X-1"],
        "note": None,
    }
]

TERMS = [
    {
        "id": "T-1",
        "label": "Sicherheits-Sollwert",
        "label_alt": "security set point",
        "definition_beleg": None,
        "statements": ["S-1", "S-5"],
        "note": None,
    },
    {
        "id": "T-2",
        "label": "benötigte Sicherheit",
        "label_alt": None,
        "definition_beleg": None,
        "statements": ["S-1", "S-2"],
        "note": None,
    },
]

RULINGS = [
    {
        "id": "X-1",
        "response": "ja",
        "note": "Interessant. TODO: weiterverfolgen.",
        "corrected_text": None,
        "relevance_override": None,
        "ts": "2026-08-31T11:20:03.246559Z",
    },
    {
        "id": "S-1",
        "response": "skip",
        "note": None,
        "corrected_text": None,
        "relevance_override": None,
        "ts": "2026-08-31T11:21:03.246559Z",
    },
    {
        "id": "GONE-1",
        "response": "ja",
        "note": "Eine Notiz zu einem Satz, den es hier nicht gibt.",
        "corrected_text": None,
        "relevance_override": None,
        "ts": "2026-08-31T11:22:03.246559Z",
    },
]

NEGATIVE_FINDINGS = [
    {
        "kind": "negative_finding",
        "file": "outcome_conventionalism.md",
        "type": "not_found",
        "claim_negated": "any occurrence of `Konformität`",
        "query": "Konformität",
        "scope": "Kapitel 15",
        "hits": "0",
        "statement": "S-4",
        "harvested_from": "test",
    },
    {
        "schema_version": 1,
        "record_type": "negative_finding",
        "finding_id": "NF-TEST",
        "befund": "Eine zweite Satzform in derselben Datei.",
        "statements": ["S-1"],
        "evidence_refs": [],
    },
    {
        "kind": "negative_finding",
        "file": "unlinked.md",
        "type": "not_found",
        "claim_negated": "etwas, das an keine Aussage gebunden ist",
        "query": "",
        "scope": "",
        "hits": "0",
    },
]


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
    _write_jsonl(root / "statements.jsonl", STATEMENTS)
    _write_jsonl(root / "terms.jsonl", TERMS)
    _write_jsonl(root / "inbox" / "inbox_X.jsonl", INBOX_X)
    _write_jsonl(root / "inbox" / "_pool.jsonl", POOL)
    _write_jsonl(root / "inbox" / "inbox_X_terms.jsonl", INBOX_X_TERMS)
    _write_jsonl(root / "checks" / "rulings_sitting_01.jsonl", RULINGS)
    _write_jsonl(root / "registry" / "negative_findings.jsonl", NEGATIVE_FINDINGS)
    return root


def add_duplicate_home(root: Path) -> Path:
    """A second home file claiming an id that already lives in one."""
    _write_jsonl(root / "inbox" / "inbox_Y.jsonl", [dict(INBOX_X[0], status="proposed")])
    return root
