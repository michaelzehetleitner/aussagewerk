"""Tests for "statements come into the store" (system/door/ingest.py).

No test touches the network: the Belegwerk is a fake door answering from a
table, which is the point of injecting it.  What the fake cannot test — that
the real Belegwerk answers this shape — is checked by a dry run against the
live door, outside these tests.

The store these tests build is its own small one rather than
tests/fixture_store.py's: the ingest command runs check_integrity.py over the
store after it writes, so the fixture has to be a store that passes it, and
the read-side fixture (evidence files deleted after ingestion, statements
without Belege) does not.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import ingest  # noqa: E402
from door.store import StoreError, load_store  # noqa: E402

TRACE = "20260901-fedcba98"
DOC = "zot_testdocument0001"
SHA = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"

QUOTE = (
    "Das erfundene Labor kann versuchen, sein Reservoir an kalibrierten "
    "Messgeräten zu erweitern."
)
SENTENCE = "Der Wunsch nach Schatten kann dem Anpflanzen schützender Hecken dienen."

SCHEMA = {
    "schema_version": 2,
    "record_types": {
        "statement": {
            "file": "statements.jsonl",
            "vocab": {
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
                "relation_type": {"values": ["is_influenced_by", "correlates_with"]},
                "sign": {"values": ["+", "-", None]},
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
                "text_lang": {"values": ["de", "en", None]},
                "relevance": {"values": ["hoch", "mittel", "niedrig", None]},
                "confidence": {"values": ["hoch", "mittel", "niedrig", None]},
                "statement_link_type": {
                    "values": ["supports", "qualifies", "contradicts", "derived_from"]
                },
            },
        },
        "process_note": {
            "file": "checks/process_notes.jsonl",
            "vocab": {
                "kind": {"values": ["tooling"]},
                "status": {"values": ["proposed", "pursue", "parked", "dropped"]},
            },
        },
        "term": {"file": "terms.jsonl"},
    },
}

STATEMENTS = [
    {
        "id": "S-1",
        "text": "Im erfundenen Modell gibt der Sicherheits-Sollwert das Ausmaß der benötigten Sicherheit vor.",
        "kind": "definition",
        "composition": "atomic",
        "status": "attested",
        "no_support_found": True,
        "terms": ["T-1"],
        "belege": [],
    },
    {
        "id": "S-2",
        "text": "Eine zweite Aussage, die schon im Store steht.",
        "kind": "causal",
        "composition": "atomic",
        "status": "proposed",
        "no_support_found": True,
        "belege": [],
    },
    # Out of the discussable set, both of them: nothing is derived from a
    # parked or a rejected statement .
    {
        "id": "S-3",
        "text": "Eine geparkte Aussage, die niemand mehr diskutiert.",
        "kind": "classification",
        "composition": "atomic",
        "status": "parked",
        "relevance": "niedrig",
        "no_support_found": True,
        "belege": [],
    },
    {
        "id": "S-4",
        "text": "Eine verworfene Aussage.",
        "kind": "classification",
        "composition": "atomic",
        "status": "rejected",
        "repair": "beleg",
        "no_support_found": True,
        "belege": [],
    },
]

# A second home file, with the highest id of the store: the next id is one past
# the largest over ALL home files, not per file.
INBOX_SEED = [
    {
        "id": "S-7",
        "text": SENTENCE,
        "kind": "causal",
        "composition": "atomic",
        "status": "proposed",
        "no_support_found": False,
        "belege": [
            {
                "doc_id": DOC,
                "text_start": 22495,
                "text_end": 22916,
                "quote": QUOTE,
                "printed_pages": ["633"],
                "work": "Example (2020)",
            }
        ],
    }
]

# An underscore file is a derived draw pool, never a home: its ids must not
# move the id counter.
POOL = [dict(INBOX_SEED[0], id="S-99")]

TERMS = [
    {
        "id": "T-1",
        "label": "Sicherheits-Sollwert",
        "label_alt": None,
        "definition_beleg": None,
        "statements": ["S-1"],
        "note": None,
    }
]


def write_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def build_store(root: Path) -> Path:
    """A small store that passes check_integrity.py."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "schema.json").write_text(json.dumps(SCHEMA, ensure_ascii=False, indent=1), "utf-8")
    write_jsonl(root / "statements.jsonl", STATEMENTS)
    write_jsonl(root / "terms.jsonl", TERMS)
    write_jsonl(root / "inbox" / "inbox_seed.jsonl", INBOX_SEED)
    write_jsonl(root / "inbox" / "_pool.jsonl", POOL)
    return root


def snapshot(root: Path) -> dict:
    """Every byte of the store, to prove a dry run changed nothing."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(Path(root).rglob("*"))
        if path.is_file()
    }


def verified_answer(
    start: int,
    end: int,
    doc_id: str = DOC,
    printed=("633",),
    route: str = "native",
    exact: bool = True,
) -> dict:
    """The shape a real cite() came back with on 2026-09-01."""
    return {
        "found": True,
        "doc_id": doc_id,
        "item_key": "TESTKEY1",
        "route": route,
        "citation": "Example (2020), p. 633",
        "citation_error": None,
        "locators": [
            {
                "text_start": start,
                "text_end": end,
                "pages": [10],
                "page_labels": ["11"],
                "printed_pages": list(printed),
                "exact": exact,
            }
        ],
        "status": "verified",
        "source": {
            "pdf_sha256": SHA,
            "page_count": 19,
            "route": route,
            "recipe_version": "ingest-v1",
        },
        "meta": {"trace_id": TRACE},
    }


class FakeDoor:
    """A Belegwerk that answers from a table. Nothing here reaches the network."""

    def __init__(self, answers: dict | None = None, trace: str = TRACE):
        self.trace = trace
        self.answers = answers if answers is not None else {}
        self.calls: list = []

    def call(self, tool: str, **args):
        self.calls.append((tool, args))
        if tool == "instructions":
            return {"section": "all", "text": "(the brief)", "trace_id": self.trace}
        if tool != "cite":
            raise AssertionError(f"the door called {tool!r}, which ingest has no business calling")
        key = (args["doc_id"], args["expected_start"], args["expected_end"])
        if key in self.answers:
            return self.answers[key]
        return verified_answer(args["expected_start"], args["expected_end"], args["doc_id"])


def beleg(start: int = 30000, end: int = 30100, doc_id: str = DOC, **extra) -> dict:
    out = {
        "doc_id": doc_id,
        "text_start": start,
        "text_end": end,
        "quote": QUOTE,
        "printed_pages": ["633"],
        "work": "Example (2020)",
    }
    out.update(extra)
    return out


class IngestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = build_store(Path(self.tmp.name) / "stores")
        self.input = Path(self.tmp.name) / "harvest.jsonl"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # --- helpers -------------------------------------------------------------

    def write_input(self, rows: list, name: str = "harvest.jsonl") -> Path:
        path = Path(self.tmp.name) / name
        write_jsonl(path, rows)
        self.input = path
        return path

    def parse(self, argv: list[str]) -> argparse.Namespace:
        """The command line as cli.py builds it: --store, then register()."""
        parser = argparse.ArgumentParser(prog="aussagewerk")
        parser.add_argument("--store", type=Path, default=self.root)
        sub = parser.add_subparsers(dest="command", required=True)
        ingest.register(sub)
        return parser.parse_args(argv)

    def ingest(self, extra: list[str] | None = None, door=None, path: Path | None = None):
        args = self.parse(["ingest", str(path or self.input)] + (extra or []))
        out = io.StringIO()
        with redirect_stdout(out):
            code = ingest.run(args, door=door if door is not None else FakeDoor())
        return code, out.getvalue()

    def written_file(self) -> Path:
        files = sorted((self.root / "inbox").glob("ingest_*.jsonl"))
        self.assertEqual(len(files), 1, f"expected one new inbox file, found {files}")
        return files[0]

    def written_records(self) -> list:
        return [
            json.loads(line)
            for line in self.written_file().read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    # --- the format ----------------------------------------------------------

    def test_an_unknown_key_is_refused_and_names_the_contract(self):
        self.write_input([{"text": "Ein Satz.", "kind": "causal", "belege": [beleg()],
                           "confidence": "hoch"}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("unknown key 'confidence'", out)
        self.assertIn("text_lang", out)  # the contract is printed with the refusal

    def test_a_record_without_text_is_refused(self):
        self.write_input([{"kind": "causal", "belege": [beleg()]}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("missing text", out)

    def test_an_agent_may_not_enter_a_statement_without_a_beleg(self):
        self.write_input([{"text": "Ein Satz ohne Beleg.", "belege": []}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("no Beleg", out)
        self.assertIn("--by mz", out)

    def test_a_kind_outside_the_vocabulary_is_refused(self):
        self.write_input([{"text": "Ein Satz.", "kind": "vermutung", "belege": [beleg()]}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("kind 'vermutung' not in the vocabulary", out)

    def test_a_term_that_is_in_no_index_is_refused(self):
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()], "terms": ["T-1", "T-404"]}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("term 'T-404'", out)
        self.assertNotIn("term 'T-1'", out)

    def test_an_unknown_key_on_a_beleg_is_refused(self):
        self.write_input([{"text": "Ein Satz.", "belege": [beleg(verified={"ts": "now"})]}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("unknown key 'verified'", out)

    def test_a_beleg_without_a_quote_is_refused(self):
        broken = beleg()
        del broken["quote"]
        self.write_input([{"text": "Ein Satz.", "belege": [broken]}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("missing 'quote'", out)

    def test_statement_author_defaults_to_llm_under_an_agent(self):
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["statement_author"], "llm")

    def test_statement_author_defaults_to_mz_under_mzs_own_entry(self):
        self.write_input([{"text": "Ein Satz des Eigentümers.", "belege": [beleg()]}])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["statement_author"], "mz")

    def test_an_agent_may_bring_mzs_sentence_and_say_so(self):
        self.write_input(
            [{"text": "Ein Satz des Eigentümers.", "belege": [beleg()], "statement_author": "mz"}]
        )
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(record["statement_author"], "mz")
        self.assertEqual(record["status"], "proposed")

    def test_a_statement_author_outside_mz_and_llm_is_refused(self):
        self.write_input(
            [{"text": "Ein Satz.", "belege": [beleg()], "statement_author": "claude"}]
        )
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("statement_author 'claude' is none of 'mz', 'llm', 'mz+llm'", out)

    def test_mz_plus_llm_names_a_draft_of_mzs_completed_by_the_model(self):
        self.write_input(
            [{"text": "Ein Satz.", "belege": [beleg()], "statement_author": "mz+llm"}]
        )
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["statement_author"], "mz+llm")

    def test_a_language_outside_de_and_en_is_refused(self):
        self.write_input([{"text": "A sentence.", "text_lang": "fr", "belege": [beleg()]}])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("text_lang 'fr'", out)

    def test_an_english_statement_keeps_its_language(self):
        self.write_input([{"text": "A sentence.", "text_lang": "en", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["text_lang"], "en")

    def test_text_lang_null_means_german(self):
        # schema.json: absent = German. An explicit null says absent.
        self.write_input([{"text": "Ein Satz.", "text_lang": None, "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["text_lang"], "de")

    def test_a_broken_line_is_refused_by_line_number(self):
        path = Path(self.tmp.name) / "broken.jsonl"
        path.write_text('{"text": "gut", "belege": []}\nnot json at all\n', encoding="utf-8")
        code, out = self.ingest(["--by", "mz"], path=path)
        self.assertEqual(code, 1)
        self.assertIn("line 2: not JSON", out)

    # --- verification --------------------------------------------------------

    def test_a_verified_beleg_carries_ts_trace_sha_and_route(self):
        self.write_input([{"text": "Ein neuer Satz.", "kind": "causal", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        block = self.written_records()[0]["belege"][0]["verified"]
        self.assertEqual(block["trace_id"], TRACE)
        self.assertEqual(block["pdf_sha256"], SHA)
        self.assertEqual(block["route"], "native")
        self.assertTrue(block["ts"].endswith("Z"))

    def test_the_run_takes_its_trace_from_one_instructions_call(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg(), beleg(40000, 40100)]}])
        door = FakeDoor()
        code, out = self.ingest(door=door)
        self.assertEqual(code, 0, out)
        self.assertEqual([tool for tool, _ in door.calls], ["instructions", "cite", "cite"])
        self.assertTrue(all(args["trace_id"] == TRACE for tool, args in door.calls[1:]))
        self.assertIn(TRACE, out)

    def test_offsets_the_belegwerk_does_not_confirm_are_refused(self):
        answers = {(DOC, 30000, 30100): verified_answer(30007, 30107)}
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()]}])
        code, out = self.ingest(door=FakeDoor(answers))
        self.assertEqual(code, 1)
        self.assertIn("no single exact locator", out)

    def test_a_quote_that_is_not_byte_identical_is_refused(self):
        answers = {(DOC, 30000, 30100): verified_answer(30000, 30100, exact=False)}
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()]}])
        code, out = self.ingest(door=FakeDoor(answers))
        self.assertEqual(code, 1)
        self.assertIn("exact=false", out)
        self.assertIn("byte-identical", out)

    def test_printed_pages_that_disagree_are_refused(self):
        answers = {(DOC, 30000, 30100): verified_answer(30000, 30100, printed=("634",))}
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()]}])
        code, out = self.ingest(door=FakeDoor(answers))
        self.assertEqual(code, 1)
        self.assertIn("printed pages disagree", out)

    def test_printed_pages_are_taken_from_the_belegwerk_when_none_are_given(self):
        without = beleg()
        del without["printed_pages"]
        answers = {(DOC, 30000, 30100): verified_answer(30000, 30100, printed=("642",))}
        self.write_input([{"text": "Ein neuer Satz.", "belege": [without]}])
        code, out = self.ingest(["--write"], door=FakeDoor(answers))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["belege"][0]["printed_pages"], ["642"])

    def test_an_unknown_printed_folio_is_not_stored_as_the_word_none(self):
        without = beleg()
        del without["printed_pages"]
        answers = {(DOC, 30000, 30100): verified_answer(30000, 30100, printed=(None,))}
        self.write_input([{"text": "Ein Satz ohne gedruckte Seitenzahl.", "belege": [without]}])
        code, out = self.ingest(["--write"], door=FakeDoor(answers))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["belege"][0]["printed_pages"], [])

    def test_unknown_folios_do_not_replace_roman_or_zero_printed_labels(self):
        without = beleg()
        del without["printed_pages"]
        for labels, expected in (((None, "iv", "v"), ["iv", "v"]), ((None, 0), ["0"])):
            with self.subTest(labels=labels):
                answers = {(DOC, 30000, 30100): verified_answer(30000, 30100, printed=labels)}
                report = ingest.verify_beleg(FakeDoor(answers), TRACE, without, ingest.now())
                self.assertTrue(report["verified"])
                self.assertEqual(report["printed_pages"], expected)

    def test_a_quote_that_is_not_found_is_refused(self):
        answers = {
            (DOC, 30000, 30100): {
                "found": False,
                "locators": [],
                "status": "not_found",
                "source": {"pdf_sha256": SHA, "route": "native"},
            }
        }
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()]}])
        code, out = self.ingest(door=FakeDoor(answers))
        self.assertEqual(code, 1)
        self.assertIn("not found in the document", out)

    def test_an_ocr_route_puts_the_badge_on_the_beleg(self):
        answers = {(DOC, 30000, 30100): verified_answer(30000, 30100, route="ocr")}
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--write"], door=FakeDoor(answers))
        self.assertEqual(code, 0, out)
        written = self.written_records()[0]["belege"][0]
        self.assertEqual(written["badges"], ["ocr"])
        self.assertEqual(written["verified"]["route"], "ocr")

    def test_a_native_route_carries_no_badge(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("badges", self.written_records()[0]["belege"][0])

    # --- all or nothing ------------------------------------------------------

    def test_one_failing_beleg_stops_the_whole_file(self):
        answers = {(DOC, 40000, 40100): verified_answer(40000, 40100, exact=False)}
        self.write_input(
            [
                {"text": "Ein guter Satz.", "belege": [beleg()]},
                {"text": "Ein Satz mit kaputtem Beleg.", "belege": [beleg(40000, 40100)]},
            ]
        )
        before = snapshot(self.root)
        code, out = self.ingest(["--write"], door=FakeDoor(answers))
        self.assertEqual(code, 1)
        self.assertEqual(snapshot(self.root), before)
        self.assertIn("nothing was written", out)
        self.assertIn("Ein guter Satz.", out)  # the report still shows the good record

    def test_one_refused_record_stops_the_whole_file(self):
        self.write_input(
            [
                {"text": "Ein guter Satz.", "belege": [beleg()]},
                {"text": "Ein Satz mit falschem kind.", "kind": "wunsch", "belege": [beleg()]},
            ]
        )
        before = snapshot(self.root)
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 1)
        self.assertEqual(snapshot(self.root), before)

    def test_every_failure_is_named_at_once(self):
        self.write_input(
            [
                {"text": "Ein Satz.", "kind": "wunsch", "belege": [beleg()]},
                {"belege": [beleg()]},
                {"text": "Dritter Satz.", "belege": [], "terms": ["T-9"]},
            ]
        )
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("kind 'wunsch'", out)
        self.assertIn("missing text", out)
        self.assertIn("term 'T-9'", out)

    # --- ids -----------------------------------------------------------------

    def test_the_next_id_is_one_past_the_largest_over_all_home_files(self):
        self.write_input(
            [
                {"text": "Erster neuer Satz.", "belege": [beleg()]},
                {"text": "Zweiter neuer Satz.", "belege": [beleg(40000, 40100)]},
            ]
        )
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual([r["id"] for r in self.written_records()], ["S-8", "S-9"])

    def test_a_derived_draw_pool_does_not_move_the_id_counter(self):
        store = load_store(self.root)
        self.assertNotIn("S-99", store.by_id)  # the pool is no home
        self.assertEqual(ingest.next_ids(store, 1), ["S-8"])

    def test_an_id_on_a_record_that_is_no_statement_still_counts(self):
        # A staged term sits in a home file too, and its id is taken.
        write_jsonl(self.root / "inbox" / "inbox_terms.jsonl", [{"id": "S-50", "label": "Term"}])
        store = load_store(self.root)
        self.assertNotIn("S-50", store.by_id)  # not a statement, so not loaded as one
        self.assertEqual(ingest.next_ids(store, 1), ["S-51"])

    def test_no_new_id_collides_with_one_already_in_the_store(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        store = load_store(self.root)
        store.require_unique_ids()  # raises if one id now lives in two homes
        self.assertIn("S-8", store.by_id)

    # --- duplicates ----------------------------------------------------------

    def test_a_re_found_wording_enters_as_a_proposed_merge(self):
        self.write_input([{"text": SENTENCE, "belege": [beleg(40000, 40100)]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(record["status"], "proposed")
        self.assertEqual(record["merge_candidate"]["target_id"], "S-7")
        self.assertEqual(record["merge_candidate"]["target_text"], SENTENCE)
        self.assertIn("merge candidate", out)

    def test_whitespace_is_normalised_when_wordings_are_compared(self):
        self.write_input([{"text": SENTENCE.replace(" ", "  "), "belege": [beleg(40000, 40100)]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["merge_candidate"]["target_id"], "S-7")

    def test_mz_re_entering_an_existing_wording_is_a_proposed_merge_too(self):
        self.write_input([{"text": SENTENCE, "belege": [beleg(40000, 40100)]}])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["status"], "proposed")
        self.assertFalse(list((self.root / "checks").glob("rulings_door_*.jsonl")))

    def test_a_same_span_re_read_is_listed_and_not_written(self):
        self.write_input([{"text": SENTENCE, "kind": "causal",
                           "belege": [beleg(22495, 22916)]}])
        answers = {(DOC, 22495, 22916): verified_answer(22495, 22916)}
        code, out = self.ingest(["--write"], door=FakeDoor(answers))
        self.assertEqual(code, 0, out)
        self.assertIn("the same spans already carry S-7", out)
        self.assertIn("not dropped", out)
        self.assertFalse(list((self.root / "inbox").glob("ingest_*.jsonl")))

    def test_a_second_beleg_makes_a_re_read_a_merge_after_all(self):
        self.write_input(
            [{"text": SENTENCE, "belege": [beleg(22495, 22916), beleg(40000, 40100)]}]
        )
        answers = {(DOC, 22495, 22916): verified_answer(22495, 22916)}
        code, out = self.ingest(["--write"], door=FakeDoor(answers))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["merge_candidate"]["target_id"], "S-7")

    def test_a_duplicate_inside_the_ingestion_file_points_at_the_first_record(self):
        self.write_input(
            [
                {"text": "Zweimal derselbe Satz.", "belege": [beleg()]},
                {"text": "Zweimal derselbe Satz.", "belege": [beleg(40000, 40100)]},
            ]
        )
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        first, second = self.written_records()
        self.assertIsNone(first["merge_candidate"])
        self.assertEqual(second["merge_candidate"]["target_id"], first["id"])
        self.assertIn("line 1 of this ingestion", out)

    def test_the_same_line_twice_in_one_file_is_refused(self):
        row = {"text": "Zweimal derselbe Satz und Beleg.", "belege": [beleg()]}
        self.write_input([row, dict(row)])
        code, out = self.ingest()
        self.assertEqual(code, 1)
        self.assertIn("repeats line 1", out)

    # --- Owner's own entries ----------------------------------------------------

    def test_mz_enters_attested_and_gets_a_ruling_line(self):
        self.write_input([{"text": "Ein Satz des Eigentümers.", "kind": "causal", "belege": [beleg()]}])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(record["status"], "attested")
        rulings = sorted((self.root / "checks").glob("rulings_door_*.jsonl"))
        self.assertEqual(len(rulings), 1)
        rows = [json.loads(line) for line in rulings[0].read_text("utf-8").splitlines() if line.strip()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], record["id"])
        self.assertEqual(rows[0]["response"], "ja")
        self.assertEqual(
            sorted(rows[0]),
            sorted(["id", "response", "note", "corrected_text", "relevance_override", "ts"]),
        )

    def test_mz_without_a_beleg_enters_conjectured_and_gets_no_ruling_line(self):
        self.write_input([{"text": "Eine Vermutung des Eigentümers.", "kind": "causal", "belege": []}])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(record["status"], "conjectured")
        self.assertTrue(record["no_support_found"])
        self.assertEqual(record["belege"], [])
        self.assertFalse(list((self.root / "checks").glob("rulings_door_*.jsonl")))

    def test_a_conjecture_needs_no_belegwerk(self):
        self.write_input([{"text": "Eine Vermutung des Eigentümers.", "belege": []}])
        door = FakeDoor()
        code, out = self.ingest(["--by", "mz"], door=door)
        self.assertEqual(code, 0, out)
        self.assertEqual(door.calls, [])
        self.assertIn("no Beleg to verify", out)

    def test_a_ruling_file_of_the_day_is_appended_to_not_replaced(self):
        self.write_input([{"text": "Erster Satz des Eigentümers.", "belege": [beleg()]}])
        code, out = self.ingest(["--by", "mz", "--write", "--label", "eins"])
        self.assertEqual(code, 0, out)
        self.write_input([{"text": "Zweiter Satz des Eigentümers.", "belege": [beleg(40000, 40100)]}],
                         name="harvest2.jsonl")
        code, out = self.ingest(["--by", "mz", "--write", "--label", "zwei"])
        self.assertEqual(code, 0, out)
        rulings = sorted((self.root / "checks").glob("rulings_door_*.jsonl"))
        self.assertEqual(len(rulings), 1)
        rows = [json.loads(line) for line in rulings[0].read_text("utf-8").splitlines() if line.strip()]
        self.assertEqual([row["id"] for row in rows], ["S-8", "S-9"])

    # --- derived statements  ----------------------------------
    #
    # A sentence Owner formulates that follows from statements already in the
    # store.  It carries no Beleg of its own: its evidence is those statements,
    # written onto it as derived_from links in the order the derivation reads.

    DERIVED = "Je mehr Normverletzung, desto mehr Missbilligung."

    def derived(self, **over) -> dict:
        record = {
            "text": self.DERIVED,
            "kind": "causal",
            "belege": [],
            "derived_from": ["S-1", "S-7", "S-2"],
            "derivation": "Aus den benannten Prämissen folgt der Satz.",
        }
        record.update(over)
        return record

    def test_mzs_derived_statement_enters_attested_with_its_links_in_order(self):
        self.write_input([self.derived(derivation="Aus S-1 und S-7 folgt mit S-2 der Satz.")])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(record["status"], "attested")
        self.assertEqual(
            record["statement_links"],
            [
                {"type": "derived_from", "target": "S-1"},
                {"type": "derived_from", "target": "S-7"},
                {"type": "derived_from", "target": "S-2"},
            ],
        )
        self.assertEqual(record["derivation"], "Aus S-1 und S-7 folgt mit S-2 der Satz.")
        self.assertEqual(record["belege"], [])
        self.assertEqual(record["statement_author"], "mz")

    def test_a_derived_statement_is_no_open_beleg_search(self):
        self.write_input([self.derived()])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        self.assertFalse(self.written_records()[0]["no_support_found"])

    def test_mzs_derived_statement_gets_its_ruling_line_like_any_attestation(self):
        self.write_input([self.derived()])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        rulings = sorted((self.root / "checks").glob("rulings_door_*.jsonl"))
        self.assertEqual(len(rulings), 1)
        rows = [
            json.loads(line)
            for line in rulings[0].read_text("utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual([row["id"] for row in rows], [self.written_records()[0]["id"]])
        self.assertEqual(rows[0]["response"], "ja")

    def test_an_agents_derived_statement_enters_proposed(self):
        self.write_input([self.derived()])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(record["status"], "proposed")
        self.assertEqual(len(record["statement_links"]), 3)

    def test_a_derived_statement_needs_no_belegwerk(self):
        self.write_input([self.derived()])
        door = FakeDoor()
        code, out = self.ingest(["--by", "mz"], door=door)
        self.assertEqual(code, 0, out)
        self.assertEqual(door.calls, [])

    def test_a_derived_statement_may_carry_a_beleg_and_it_is_reported(self):
        self.write_input([self.derived(belege=[beleg()])])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        self.assertIn("also carries a Beleg of its own", out)
        record = self.written_records()[0]
        self.assertEqual(len(record["belege"]), 1)
        self.assertEqual(len(record["statement_links"]), 3)
        self.assertFalse(record["no_support_found"])

    def test_a_target_that_is_in_no_statement_of_the_store_is_refused(self):
        self.write_input([self.derived(derived_from=["S-1", "S-404"])])
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("'S-404', which is no statement of this store", out)
        self.assertNotIn("'S-1', which is no statement", out)

    def test_a_parked_target_is_refused(self):
        self.write_input([self.derived(derived_from=["S-1", "S-3"])])
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("derived_from names S-3, whose status is 'parked'", out)
        self.assertIn("discussable set", out)

    def test_a_rejected_target_is_refused(self):
        self.write_input([self.derived(derived_from=["S-1", "S-4"])])
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("derived_from names S-4, whose status is 'rejected'", out)

    def test_a_statement_derived_from_its_own_sentence_is_refused(self):
        self.write_input(
            [self.derived(text=STATEMENTS[0]["text"], derived_from=["S-1", "S-2"])]
        )
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("which carries this very sentence", out)

    def test_a_target_named_twice_is_refused(self):
        self.write_input([self.derived(derived_from=["S-1", "S-1"])])
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("names 'S-1' twice", out)

    def test_one_target_without_a_beleg_is_no_derivation(self):
        self.write_input([self.derived(derived_from=["S-1"])])
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("derived_from names 1 statement", out)
        self.assertIn("at least 2", out)

    # One statement beside a Beleg of the record's own IS a derivation: the
    # passage is a premise too, so nothing is being restated.
    def test_one_target_beside_a_beleg_is_a_derivation(self):
        self.write_input([self.derived(derived_from=["S-1"], belege=[beleg()])])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        self.assertIn("abgeleitet aus: S-1", out)
        written = load_store(self.root).by_id["S-8"]
        self.assertEqual(written.status, "attested")
        self.assertEqual(written.derived_from, ["S-1"])
        self.assertEqual(len(written.belege), 1)

    def test_derived_from_must_be_a_list_of_ids(self):
        self.write_input([self.derived(derived_from="S-1, S-2")])
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("derived_from must be a list of statement ids", out)

    def test_a_derivation_without_derived_from_is_refused(self):
        self.write_input(
            [
                {
                    "text": "Ein Satz mit Ableitung, aber ohne Prämissen.",
                    "belege": [beleg()],
                    "derivation": "So folgt es.",
                }
            ]
        )
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 1)
        self.assertIn("derivation without derived_from", out)

    def test_a_derived_statement_requires_an_explanation_and_writes_nothing(self):
        before = snapshot(self.root)
        self.write_input([self.derived(derivation=None)])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 1)
        self.assertIn("derived_from requires derivation", out)
        self.assertEqual(snapshot(self.root), before)

    def test_one_refused_derived_record_writes_nothing_at_all(self):
        before = snapshot(self.root)
        self.write_input(
            [
                {"text": "Ein ganz normaler Satz.", "belege": [beleg()]},
                self.derived(derived_from=["S-1", "S-404"]),
            ]
        )
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 1)
        self.assertEqual(snapshot(self.root), before)

    def test_the_dry_run_shows_the_links_and_the_status_each_record_would_get(self):
        before = snapshot(self.root)
        self.write_input([self.derived(derivation="Aus den drei Sätzen folgt der Satz.")])
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 0, out)
        self.assertEqual(snapshot(self.root), before)
        self.assertIn("abgeleitet aus: S-1, S-7, S-2", out)
        self.assertIn("Ableitung: Aus den drei Sätzen folgt der Satz.", out)
        self.assertIn("S-8 · attested", out)
        self.assertIn("1 derived statements · S-8 from S-1, S-7, S-2 → attested", out)

    def test_a_record_without_derived_from_carries_no_links_at_all(self):
        self.write_input([{"text": "Ein ganz normaler Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertNotIn("statement_links", record)
        self.assertNotIn("derivation", record)
        self.assertNotIn("abgeleitet aus", out)

    # --- dry run and write ---------------------------------------------------

    def test_a_dry_run_changes_no_byte_of_the_store(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        before = snapshot(self.root)
        code, out = self.ingest()
        self.assertEqual(code, 0, out)
        self.assertEqual(snapshot(self.root), before)
        self.assertIn("dry run", out)
        self.assertIn("S-8", out)  # it still says which id it would assign

    def test_write_adds_exactly_one_file(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        before = set(snapshot(self.root))
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        after = set(snapshot(self.root))
        self.assertEqual(len(after - before), 1)
        self.assertTrue(next(iter(after - before)).startswith("inbox/ingest_"))

    def test_write_by_mz_adds_the_records_file_and_the_rulings_file(self):
        self.write_input([{"text": "Ein Satz des Eigentümers.", "belege": [beleg()]}])
        before = set(snapshot(self.root))
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        added = set(snapshot(self.root)) - before
        self.assertEqual(len(added), 2)
        self.assertTrue(any(name.startswith("checks/rulings_door_") for name in added))

    def test_the_written_record_carries_the_keys_the_store_uses(self):
        self.write_input(
            [
                {
                    "text": "Ein neuer Satz.",
                    "kind": "causal",
                    "terms": ["T-1"],
                    "origin": "Ernte aus einem erfundenen Thread 2026-09-01",
                    "belege": [beleg()],
                }
            ]
        )
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(
            list(record),
            [
                "id",
                "text",
                "text_lang",
                "kind",
                "composition",
                "belege",
                "terms",
                "no_support_found",
                "status",
                "origin",
                "statement_author",
                "merge_candidate",
                "confidence",
            ],
        )
        self.assertEqual(record["text_lang"], "de")
        self.assertEqual(record["composition"], "atomic")
        self.assertFalse(record["no_support_found"])
        self.assertIsNone(record["confidence"])
        self.assertIsNone(record["merge_candidate"])
        self.assertTrue(record["origin"].startswith("Ernte aus einem erfundenen Thread 2026-09-01; "))
        self.assertIn("door ingest ", record["origin"])
        self.assertIn(f"trace {TRACE}", record["origin"])
        self.assertIn("from harvest.jsonl", record["origin"])

    def test_a_record_without_a_kind_carries_no_kind_key(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("kind", self.written_records()[0])

    def test_the_written_store_still_passes_the_integrity_check(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--write"])
        self.assertEqual(code, 0, out)
        self.assertIn("integrity: OK", out)

    def test_an_existing_target_file_is_refused(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        args = self.parse(["ingest", str(self.input), "--label", "besetzt"])
        target = ingest.target_path(self.root, ingest.now(), "besetzt")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("", encoding="utf-8")
        with self.assertRaises(StoreError) as caught:
            ingest.run(args, door=FakeDoor())
        self.assertIn("already exists", str(caught.exception))

    def test_the_label_is_sanitised_for_a_file_name(self):
        self.assertEqual(ingest.sanitise_label("Ernte H9"), "ernte-h9")
        self.assertEqual(ingest.sanitise_label("inbox_H9.jsonl"), "inbox_h9-jsonl")
        self.assertEqual(ingest.sanitise_label("../../etc/passwd"), "etc-passwd")
        self.assertEqual(ingest.sanitise_label("???"), "")

    def test_json_output_names_every_record_and_its_belege(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--json"])
        self.assertEqual(code, 0, out)
        payload = json.loads(out)
        self.assertEqual(payload["act"], "ingest")
        self.assertFalse(payload["written"])
        self.assertEqual(payload["trace_id"], TRACE)
        self.assertEqual(payload["records"][0]["action"], "write")
        self.assertTrue(payload["records"][0]["belege"][0]["verified"])

    def test_json_output_after_a_write_carries_the_integrity_line(self):
        self.write_input([{"text": "Ein neuer Satz.", "belege": [beleg()]}])
        code, out = self.ingest(["--json", "--write"])
        self.assertEqual(code, 0, out)
        payload = json.loads(out)
        self.assertTrue(payload["written"])
        self.assertEqual(payload["integrity"], "integrity: OK")
        self.assertEqual(payload["target"], self.written_file().name and
                         str(self.written_file().relative_to(self.root)))

    def test_json_output_of_a_refused_run_names_the_refusals(self):
        self.write_input([{"text": "Ein Satz.", "kind": "wunsch", "belege": [beleg()]}])
        code, out = self.ingest(["--json"])
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["records"][0]["action"], "refused")
        self.assertIn("kind 'wunsch'", payload["records"][0]["refusals"][0])

    # --- --status proposed: Owner's hand, held for his ruling --------------------

    def test_mz_with_status_proposed_enters_proposed_and_writes_no_ruling(self):
        self.write_input([{"text": "Ein Satz des Eigentümers, noch zu prüfen.", "belege": [beleg()]}])
        code, out = self.ingest(["--by", "mz", "--status", "proposed", "--write"])
        self.assertEqual(code, 0, out)
        record = self.written_records()[0]
        self.assertEqual(record["status"], "proposed")
        self.assertEqual(record["statement_author"], "mz")
        self.assertIn("by mz", record["origin"])
        self.assertFalse(list((self.root / "checks").glob("rulings_door_*.jsonl")))
        self.assertIn("status proposed (--status)", out)

    def test_status_proposed_is_refused_under_an_agents_hand(self):
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()]}])
        before = snapshot(self.root)
        with self.assertRaises(StoreError) as caught:
            self.ingest(["--status", "proposed", "--write"])
        self.assertIn("--by mz", str(caught.exception))
        self.assertEqual(snapshot(self.root), before)

    def test_status_proposed_is_refused_with_answers(self):
        self.write_input([{"text": "Ein Satz.", "belege": [beleg()]}])
        with self.assertRaises(StoreError) as caught:
            self.ingest(["--by", "mz", "--status", "proposed", "--answers"])
        self.assertIn("--answers", str(caught.exception))

    def test_status_proposed_refuses_a_record_without_evidence(self):
        self.write_input([{"text": "Eine Vermutung ohne Beleg.", "belege": []}])
        code, out = self.ingest(["--by", "mz", "--status", "proposed", "--write"])
        self.assertEqual(code, 1)
        self.assertIn("without --status it enters conjectured", out)
        self.assertFalse(list((self.root / "inbox").glob("ingest_*.jsonl")))

    def test_without_status_mzs_entry_is_attested_as_before(self):
        args = self.parse(["ingest", str(self.input), "--by", "mz"])
        self.assertIsNone(args.status)
        self.write_input([{"text": "Ein Satz des Eigentümers.", "belege": [beleg()]}])
        code, out = self.ingest(["--by", "mz", "--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["status"], "attested")

    # --- in-process: enter_records (the Werkbank's call) ---------------------

    def test_enter_records_dry_run_writes_nothing_and_says_what_it_would_enter(self):
        before = snapshot(self.root)
        result = ingest.enter_records(
            self.root, [{"text": "Ein neuer Satz des Eigentümers.", "belege": [beleg()]}],
            by="mz", source_name="werkbank-neu", door=FakeDoor(),
        )
        self.assertEqual(snapshot(self.root), before)
        self.assertFalse(result["written"])
        self.assertFalse(result["failed"])
        self.assertEqual(result["records"][0]["id"], "S-8")
        self.assertEqual(result["planned"][0]["status"], "attested")
        self.assertEqual(result["planned"][0]["belege"], [[DOC, 30000, 30100]])

    def test_enter_records_writes_the_same_act_as_the_command(self):
        records = [{"text": "Ein neuer Satz des Eigentümers.", "belege": [beleg()]}]
        dry = ingest.enter_records(
            self.root, records, by="mz", source_name="werkbank-neu", door=FakeDoor()
        )
        result = ingest.enter_records(
            self.root, records, by="mz", source_name="werkbank-neu", door=FakeDoor(),
            write=True, expected=dry["planned"],
        )
        self.assertTrue(result["written"], result)
        self.assertEqual(result["integrity"], "integrity: OK")
        record = self.written_records()[0]
        self.assertEqual((record["id"], record["status"]), ("S-8", "attested"))
        self.assertIn("from werkbank-neu", record["origin"])
        self.assertTrue(list((self.root / "checks").glob("rulings_door_*.jsonl")))

    def test_enter_records_writes_nothing_when_the_plan_changed_since_the_dry_run(self):
        records = [{"text": "Ein neuer Satz des Eigentümers.", "belege": [beleg()]}]
        dry = ingest.enter_records(
            self.root, records, by="mz", source_name="werkbank-neu", door=FakeDoor()
        )
        expected = [dict(dry["planned"][0], status="proposed")]
        before = snapshot(self.root)
        result = ingest.enter_records(
            self.root, records, by="mz", source_name="werkbank-neu", door=FakeDoor(),
            write=True, expected=expected,
        )
        self.assertFalse(result["written"])
        self.assertEqual(result["changed"], dry["planned"])
        self.assertEqual(snapshot(self.root), before)

    def test_enter_records_with_status_proposed_under_mz(self):
        result = ingest.enter_records(
            self.root, [{"text": "Ein Satz des Eigentümers zum Prüfen.", "belege": [beleg()]}],
            by="mz", status="proposed", source_name="werkbank-neu", door=FakeDoor(),
            write=True,
        )
        self.assertTrue(result["written"], result)
        self.assertEqual(result["status_asked"], "proposed")
        self.assertEqual(self.written_records()[0]["status"], "proposed")
        self.assertFalse(list((self.root / "checks").glob("rulings_door_*.jsonl")))

    def test_enter_records_refuses_status_proposed_under_an_agent(self):
        with self.assertRaises(StoreError):
            ingest.enter_records(
                self.root, [{"text": "Ein Satz.", "belege": [beleg()]}],
                by="agent", status="proposed", source_name="werkbank-neu", door=FakeDoor(),
            )

    def test_enter_records_reports_a_failing_beleg_and_writes_nothing(self):
        door = FakeDoor(answers={(DOC, 30000, 30100): {"found": False, "status": "not_found"}})
        before = snapshot(self.root)
        result = ingest.enter_records(
            self.root, [{"text": "Ein Satz.", "belege": [beleg()]}],
            by="mz", source_name="werkbank-neu", door=door, write=True,
        )
        self.assertTrue(result["failed"])
        self.assertFalse(result["written"])
        self.assertFalse(result["records"][0]["belege"][0]["verified"])
        self.assertEqual(snapshot(self.root), before)

    # --- wiring --------------------------------------------------------------

    def test_register_adds_the_subcommand_and_its_handler(self):
        args = self.parse(["ingest", "some.jsonl"])
        self.assertEqual(args.command, "ingest")
        self.assertIs(args.handler, ingest.run)
        self.assertEqual(args.by, "agent")
        self.assertFalse(args.write)


if __name__ == "__main__":
    unittest.main()
