"""Markdown ingestion, derived work labels and invented table evidence, checked.

1. A harvest is a note.  `ingest` takes a Markdown note as well as a .jsonl
   file: the thread's prose and exactly one fenced ```jsonl block.  The door
   reads the block and never the prose; zero blocks or two are a refusal.  A
   file ingested out of the waiting room moves to harvested/ afterwards, the
   note with one line at its end — and nothing moves for a dry run or a
   refusal.
2. `work` is derived.  A Beleg that names no work gets one from the
   Belegwerk's papers() answer about its document, once per document per run;
   a work the ingestion gives is kept exactly as given.
3. The table Beleg.  A Beleg is a passage or a table cell, never a mixture;
   a cell is verified through table() and refused unless exactly one cell
   comes back carrying byte for byte the value the Beleg recorded.

No test touches the network: the Belegwerk is a fake door answering out of a
table, and all passage and table evidence here is invented.
The tests that write a database skip cleanly where dolt is not installed.
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _path in (str(_HERE.parent), str(_HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import fixture_sets  # noqa: E402
from door import ask as ask_module  # noqa: E402
from door import cli  # noqa: E402
from door import ingest  # noqa: E402
from door import select as select_module  # noqa: E402
from door import store as store_module  # noqa: E402
from door.store import StoreError  # noqa: E402
from test_door_ingest import (  # noqa: E402  (the small store that passes the checker)
    DOC,
    QUOTE,
    SHA,
    TRACE,
    build_store,
    verified_answer,
    write_jsonl,
)

DOLT_THERE = shutil.which(store_module.DOLT) is not None

# Invented table evidence: soft-hyphen and whitespace witnesses must stay exact.

TABLE_DOC = "zot_demo_063b9f"
TABLE_SHA = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
TABLE_INDEX = 4
ROW_EXO = "Externe Verfahren"
ROW_ENDO = "Interne Verfahren"
COLUMN_FAMILY = "Verfahren zur Messwiederholung"
COLUMN_SEX = "Verfahren zur Mess­ wiederholung"
VALUE_ENDO_SEX = "Probe Blau Probe Grün Probe Gelb"

TABLE_CELLS = [
    {
        "value": "Probe Rot Probe Orange",
        "row_header": ROW_EXO,
        "column_header": COLUMN_FAMILY,
        "pages": [17],
        "printed_pages": ["341"],
    },
    {
        "value": "Probe Weiß Probe Grau",
        "row_header": ROW_EXO,
        "column_header": COLUMN_SEX,
        "pages": [17],
        "printed_pages": ["341"],
    },
    {
        "value": "Probe Violett Probe Braun Probe Schwarz",
        "row_header": ROW_ENDO,
        "column_header": COLUMN_FAMILY,
        "pages": [17],
        "printed_pages": ["341"],
    },
    {
        "value": VALUE_ENDO_SEX,
        "row_header": ROW_ENDO,
        "column_header": COLUMN_SEX,
        "pages": [17],
        "printed_pages": ["341"],
    },
]

PAPERS = {
    TABLE_DOC: {
        "doc_id": TABLE_DOC,
        "title": "Messverfahren im erfundenen Labor",
        "authors": [{"lastName": "Example", "firstName": "Robin"}],
        "year": None,
    },
    DOC: {
        "doc_id": DOC,
        "title": "Kapitel 3: Einfache Messverfahren",
        "authors": [{"lastName": "Example", "firstName": "Robin"}],
        "year": 2020,
    },
}

TABLE_STATEMENT = (
    "Example ordnet die Messverfahren in externe und interne Verfahren."
)


def table_beleg(**over) -> dict:
    """A table Beleg as the ingestion format carries one."""
    beleg = {
        "doc_id": TABLE_DOC,
        "table": TABLE_INDEX,
        "row": ROW_ENDO,
        "column": COLUMN_SEX,
        "value": VALUE_ENDO_SEX,
        "printed_pages": ["341"],
    }
    beleg.update(over)
    for key, value in list(beleg.items()):
        if value is None and key != "value":
            del beleg[key]
    return beleg


def passage_beleg(start: int = 30000, end: int = 30100, **over) -> dict:
    beleg = {
        "doc_id": DOC,
        "text_start": start,
        "text_end": end,
        "quote": QUOTE,
        "printed_pages": ["633"],
    }
    beleg.update(over)
    return beleg


class FakeDoor:
    """A Belegwerk that answers cite(), table() and papers() from a table.

    The table filter matches a header the way the real one does — case-folded
    substring, so a short header may select a cell and an ambiguous one selects
    two.  `cells`, `papers` and `route` are the knobs: they are what the
    verification exists to catch.
    """

    def __init__(self, trace: str = TRACE, cells=None, papers=None, route: str = "ocr"):
        self.trace = trace
        self.cells = TABLE_CELLS if cells is None else cells
        self.papers = PAPERS if papers is None else papers
        self.route = route
        self.calls: list = []

    def table_answer(self, args: dict) -> dict:
        row, column = args.get("row"), args.get("column")
        cells = [
            cell
            for cell in self.cells
            if (row is None or row.casefold() in cell["row_header"].casefold())
            and (column is None or column.casefold() in cell["column_header"].casefold())
        ]
        return {
            "doc_id": args["doc_id"],
            "index": args["index"],
            "label": "5",
            "caption": "Tab. 1: Übersicht über erfundene Messverfahren",
            "pages": [17],
            "printed_pages": ["341"],
            "rows": 2,
            "columns": 2,
            "row_headers": [ROW_EXO, ROW_ENDO],
            "column_headers": [COLUMN_FAMILY, COLUMN_SEX],
            "cells": [dict(cell) for cell in cells],
            "header_quality": "inferred",
            "title": "Messverfahren im erfundenen Labor",
            "source": {
                "pdf_sha256": TABLE_SHA,
                "page_count": 28,
                "route": self.route,
                "recipe_version": "v5-attested-compound-hyphens",
            },
        }

    def call(self, tool: str, **args):
        self.calls.append((tool, dict(args)))
        if tool == "instructions":
            return {"section": "all", "text": "(the brief)", "trace_id": self.trace}
        if tool == "papers":
            found = [
                self.papers[doc] for doc in args.get("doc_ids") or [] if doc in self.papers
            ]
            return {"papers": found, "total": len(found), "returned": len(found)}
        if tool == "table":
            return self.table_answer(args)
        if tool == "cite":
            return verified_answer(args["expected_start"], args["expected_end"], args["doc_id"])
        raise AssertionError(f"the door called {tool!r}, which ingest has no business calling")


def note(prose: str, records: list, tag: str = "jsonl") -> str:
    """A harvest note: prose for the owner, one fenced block for the door."""
    lines = [prose, "", f"```{tag}"]
    lines += [json.dumps(record, ensure_ascii=False) for record in records]
    lines += ["```", ""]
    return "\n".join(lines)


class DoorTest(unittest.TestCase):
    """A small file store, and the door run over it."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = build_store(Path(self.tmp.name) / "stores")

    def parse(self, argv: list[str]) -> argparse.Namespace:
        parser = argparse.ArgumentParser(prog="aussagewerk")
        parser.add_argument("--store", type=Path, default=self.root)
        sub = parser.add_subparsers(dest="command", required=True)
        ingest.register(sub)
        return parser.parse_args(argv)

    def ingest(self, path: Path, extra: list[str] | None = None, door=None):
        args = self.parse(["ingest", str(path)] + (extra or []))
        out = io.StringIO()
        with redirect_stdout(out):
            code = ingest.run(args, door=door if door is not None else FakeDoor())
        return code, out.getvalue()

    def write_note(self, text: str, name: str = "besitz.md", where: str = "waiting") -> Path:
        path = Path(self.root) / where / name if where else Path(self.tmp.name) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def written_records(self) -> list:
        files = sorted((self.root / "inbox").glob("ingest_*.jsonl"))
        self.assertEqual(len(files), 1, f"expected one new inbox file, found {files}")
        return [
            json.loads(line)
            for line in files[0].read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


# --- 1. a harvest is a note --------------------------------------------------

PROSE = """# Ernte aus einem erfundenen Faden

Zwei Absätze Prosa für den Eigentümer. Hier steht, was der Faden gefragt hat und warum
diese Sätze daraus geworden sind.

Und hier steht sogar etwas, das wie ein Datensatz aussieht —
{"text": "Prosa, die kein Datensatz ist.", "belege": []} — und trotzdem Prosa
bleibt, weil die Tür nur den Block liest.
"""


class NoteTest(DoorTest):
    def test_a_note_with_one_block_is_read_and_the_prose_is_not(self):
        path = self.write_note(
            note(PROSE, [{"text": "Ein Satz aus dem Block.", "belege": [passage_beleg()]}])
        )
        code, out = self.ingest(path)
        self.assertEqual(code, 0, out)
        self.assertIn("Ein Satz aus dem Block.", out)
        self.assertNotIn("Prosa, die kein Datensatz ist.", out)
        self.assertIn("the prose is not read", out)
        self.assertIn("S-8", out)

    def test_the_block_is_read_the_same_way_a_jsonl_file_is(self):
        record = {"text": "Ein Satz aus dem Block.", "belege": [passage_beleg()]}
        as_note = self.write_note(note(PROSE, [record]))
        code, out = self.ingest(as_note, ["--write"])
        self.assertEqual(code, 0, out)
        from_note = self.written_records()

        other = build_store(Path(self.tmp.name) / "stores_two")
        plain = Path(self.tmp.name) / "harvest.jsonl"
        write_jsonl(plain, [record])
        args = self.parse(["ingest", str(plain), "--write"])
        args.store = other
        out2 = io.StringIO()
        with redirect_stdout(out2):
            code = ingest.run(args, door=FakeDoor())
        self.assertEqual(code, 0, out2.getvalue())
        from_file = [
            json.loads(line)
            for line in sorted((other / "inbox").glob("ingest_*.jsonl"))[0]
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        # Everything but the origin line, which names the file it came from.
        for row in (from_note[0], from_file[0]):
            row.pop("origin")
            for beleg in row["belege"]:
                beleg["verified"] = dict(beleg["verified"], ts=None)
        self.assertEqual(from_note, from_file)

    def test_a_note_without_a_block_is_refused(self):
        path = self.write_note("# Nur Prosa\n\nKein Block, nirgends.\n")
        with self.assertRaises(StoreError) as caught:
            self.ingest(path)
        self.assertIn("no ```jsonl block", str(caught.exception))
        self.assertIn("never the prose", str(caught.exception))

    def test_two_blocks_are_refused_and_the_lines_are_named(self):
        text = note(PROSE, [{"text": "Erster Block.", "belege": []}])
        text += note("Und noch ein Block.", [{"text": "Zweiter Block.", "belege": []}])
        path = self.write_note(text)
        with self.assertRaises(StoreError) as caught:
            self.ingest(path)
        message = str(caught.exception)
        self.assertIn("2 ```jsonl blocks", message)
        self.assertIn("opened on lines", message)

    def test_a_block_that_is_never_closed_is_refused(self):
        path = self.write_note('# Ernte\n\n```jsonl\n{"text": "Ein Satz."}\n')
        with self.assertRaises(StoreError) as caught:
            self.ingest(path)
        self.assertIn("never closed", str(caught.exception))

    def test_a_jsonl_fence_inside_another_block_opens_nothing(self):
        path = self.write_note(
            "# Ernte\n\n```text\n```jsonl\n"
            '{"text": "Ein Satz im Beispielblock.", "belege": []}\n```\n'
        )
        with self.assertRaises(StoreError) as caught:
            self.ingest(path)
        self.assertIn("no ```jsonl block", str(caught.exception))

    def test_a_broken_line_is_named_by_the_notes_own_line_number(self):
        text = note(PROSE, [{"text": "Gut.", "belege": [passage_beleg()]}])
        text = text.replace('{"text": "Gut."', "kein JSON\n{\"text\": \"Gut.\"", 1)
        path = self.write_note(text)
        code, out = self.ingest(path)
        self.assertEqual(code, 1)
        broken = next(
            number
            for number, line in enumerate(text.splitlines(), 1)
            if line == "kein JSON"
        )
        self.assertIn(f"line {broken}: not JSON", out)

    # -- the waiting room

    def harvested(self, name: str = "besitz.md") -> Path:
        return Path(self.root) / "harvested" / name

    def test_a_note_out_of_the_waiting_room_moves_and_gets_its_line(self):
        path = self.write_note(
            note(PROSE, [{"text": "Ein Satz aus dem Block.", "belege": [passage_beleg()]}])
        )
        code, out = self.ingest(path, ["--write"])
        self.assertEqual(code, 0, out)
        self.assertFalse(path.exists())
        moved = self.harvested()
        self.assertTrue(moved.is_file())
        text = moved.read_text(encoding="utf-8")
        self.assertIn("Zwei Absätze Prosa für den Eigentümer.", text)  # the note is intact
        last = text.splitlines()[-1]
        self.assertTrue(last.startswith("ingested "), last)
        self.assertIn("· 1 statements S-8–S-8 ·", last)
        self.assertIn(f"· trace {TRACE} ·", last)
        self.assertIn("· Dolt commit none", last)  # a file store makes no commit
        self.assertIn("moved out of the waiting room: harvested/besitz.md", out)

    def test_a_dry_run_moves_nothing(self):
        path = self.write_note(
            note(PROSE, [{"text": "Ein Satz.", "belege": [passage_beleg()]}])
        )
        code, out = self.ingest(path)
        self.assertEqual(code, 0, out)
        self.assertTrue(path.is_file())
        self.assertFalse(self.harvested().exists())
        self.assertNotIn("moved out of the waiting room", out)

    def test_a_refusal_moves_nothing(self):
        path = self.write_note(
            note(PROSE, [{"text": "Ein Satz.", "kind": "wunsch", "belege": [passage_beleg()]}])
        )
        code, out = self.ingest(path, ["--write"])
        self.assertEqual(code, 1)
        self.assertTrue(path.is_file())
        self.assertFalse(self.harvested().exists())

    def test_a_jsonl_file_in_the_waiting_room_moves_too_and_untouched(self):
        path = Path(self.root) / "waiting" / "ernte.jsonl"
        write_jsonl(path, [{"text": "Ein Satz aus der Datei.", "belege": [passage_beleg()]}])
        before = path.read_bytes()
        code, out = self.ingest(path, ["--write"])
        self.assertEqual(code, 0, out)
        self.assertFalse(path.exists())
        moved = Path(self.root) / "harvested" / "ernte.jsonl"
        self.assertEqual(moved.read_bytes(), before)
        self.assertIn("moved out of the waiting room: harvested/ernte.jsonl", out)
        self.assertIn("moved untouched", out)

    def test_the_json_report_says_where_the_note_went(self):
        path = self.write_note(
            note(PROSE, [{"text": "Ein Satz.", "belege": [passage_beleg()]}])
        )
        code, out = self.ingest(path, ["--write", "--json"])
        self.assertEqual(code, 0, out)
        payload = json.loads(out)
        self.assertTrue(payload["moved"]["moved"])
        self.assertEqual(payload["moved"]["relative"], "harvested/besitz.md")
        self.assertTrue(payload["moved"]["line"].startswith("ingested "))
        self.assertEqual(payload["schema_added"], [])

    def test_a_note_outside_the_waiting_room_stays_where_it_is(self):
        path = self.write_note(
            note(PROSE, [{"text": "Ein Satz.", "belege": [passage_beleg()]}]), where=""
        )
        code, out = self.ingest(path, ["--write"])
        self.assertEqual(code, 0, out)
        self.assertTrue(path.is_file())
        self.assertFalse((Path(self.root) / "harvested").exists())
        self.assertNotIn("waiting room", out)

    def test_a_name_already_taken_in_harvested_is_not_overwritten(self):
        kept = self.harvested()
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text("eine ältere Ernte gleichen Namens\n", encoding="utf-8")
        path = self.write_note(
            note(PROSE, [{"text": "Ein Satz.", "belege": [passage_beleg()]}])
        )
        code, out = self.ingest(path, ["--write"])
        self.assertEqual(code, 0, out)  # the act stands; only the move did not happen
        self.assertTrue(path.is_file())
        self.assertEqual(kept.read_text(encoding="utf-8"), "eine ältere Ernte gleichen Namens\n")
        self.assertIn("NOT moved out of the waiting room", out)
        self.assertIn("is already there", out)


# --- 2. the work, derived ----------------------------------------------------


class WorkTest(DoorTest):
    def test_the_form_of_a_derived_work(self):
        def paper(names, year=2020, title="Ein Titel"):
            return {
                "authors": [{"lastName": name} for name in names],
                "year": year,
                "title": title,
            }

        self.assertEqual(
            ingest.work_from_paper(paper(["Example"])), "Example (2020). Ein Titel"
        )
        self.assertEqual(
            ingest.work_from_paper(paper(["Example", "Preuschoft"])),
            "Example & Preuschoft (2020). Ein Titel",
        )
        self.assertEqual(
            ingest.work_from_paper(paper(["Gubler", "Example", "Lamb"])),
            "Gubler, Example & Lamb (2020). Ein Titel",
        )
        self.assertEqual(
            ingest.work_from_paper(paper(["Gubler", "Example", "Lamb", "Keller"])),
            "Gubler et al. (2020). Ein Titel",
        )
        self.assertEqual(
            ingest.work_from_paper(paper(["Example"], year=None)),
            "Example (o. J.). Ein Titel",
        )

    def test_a_beleg_without_work_gets_one_from_papers(self):
        path = Path(self.tmp.name) / "ohne_werk.jsonl"
        write_jsonl(path, [{"text": "Ein Satz ohne Werkangabe.", "belege": [passage_beleg()]}])
        code, out = self.ingest(path, ["--write"])
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.written_records()[0]["belege"][0]["work"],
            "Example (2020). Kapitel 3: Einfache Messverfahren",
        )
        self.assertIn("work (derived): Example (2020).", out)

    def test_a_work_the_ingestion_gives_is_kept_exactly(self):
        path = Path(self.tmp.name) / "mit_werk.jsonl"
        write_jsonl(
            path,
            [
                {
                    "text": "Ein Satz mit eigener Werkangabe.",
                    "belege": [passage_beleg(work="Example (2020), Beispiele aus einem erfundenen Messlabor")],
                }
            ],
        )
        door = FakeDoor()
        code, out = self.ingest(path, ["--write"], door=door)
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.written_records()[0]["belege"][0]["work"],
            "Example (2020), Beispiele aus einem erfundenen Messlabor",
        )
        self.assertNotIn("papers", [tool for tool, _ in door.calls])
        self.assertIn("work (as given):", out)

    def test_papers_is_asked_once_per_document_however_many_belege(self):
        path = Path(self.tmp.name) / "zwei.jsonl"
        write_jsonl(
            path,
            [
                {"text": "Erster Satz.", "belege": [passage_beleg()]},
                {
                    "text": "Zweiter Satz.",
                    "belege": [passage_beleg(40000, 40100), table_beleg()],
                },
            ],
        )
        door = FakeDoor()
        code, out = self.ingest(path, ["--write"], door=door)
        self.assertEqual(code, 0, out)
        asked = [args["doc_ids"] for tool, args in door.calls if tool == "papers"]
        self.assertEqual(asked, [[DOC], [TABLE_DOC]])

    def test_a_document_the_belegwerk_cannot_name_is_refused(self):
        path = Path(self.tmp.name) / "unbekannt.jsonl"
        write_jsonl(path, [{"text": "Ein Satz.", "belege": [passage_beleg()]}])
        code, out = self.ingest(path, door=FakeDoor(papers={}))
        self.assertEqual(code, 1)
        self.assertIn("no work given and the Belegwerk names no paper", out)

    def test_the_derived_work_carries_the_trace_like_every_other_call(self):
        path = Path(self.tmp.name) / "trace.jsonl"
        write_jsonl(path, [{"text": "Ein Satz.", "belege": [passage_beleg()]}])
        door = FakeDoor()
        code, out = self.ingest(path, door=door)
        self.assertEqual(code, 0, out)
        self.assertTrue(all(args.get("trace_id") == TRACE for tool, args in door.calls[1:]))


# --- 3. the table Beleg: the contract ----------------------------------------


class TableContractTest(DoorTest):
    def refuse(self, beleg: dict) -> str:
        path = Path(self.tmp.name) / "tabelle.jsonl"
        write_jsonl(path, [{"text": "Ein Satz.", "belege": [beleg]}])
        code, out = self.ingest(path)
        self.assertEqual(code, 1, out)
        return out

    def test_a_beleg_mixing_the_two_shapes_is_refused(self):
        out = self.refuse(dict(table_beleg(), quote=QUOTE))
        self.assertIn("mixes the two Beleg shapes", out)

    def test_a_beleg_of_neither_shape_is_refused(self):
        out = self.refuse({"doc_id": TABLE_DOC, "printed_pages": ["341"]})
        self.assertIn("neither shape", out)

    def test_a_table_beleg_without_its_value_is_refused(self):
        beleg = table_beleg()
        del beleg["value"]
        out = self.refuse(beleg)
        self.assertIn("missing 'value' (table Beleg)", out)

    def test_a_table_beleg_without_its_column_is_refused(self):
        beleg = table_beleg()
        del beleg["column"]
        out = self.refuse(beleg)
        self.assertIn("missing 'column' (table Beleg)", out)

    def test_an_unknown_key_on_a_table_beleg_is_refused(self):
        out = self.refuse(dict(table_beleg(), witness="bild.png"))
        self.assertIn("unknown key 'witness' — a table Beleg carries", out)

    def test_a_table_index_that_is_not_a_whole_number_is_refused(self):
        out = self.refuse(dict(table_beleg(), table="4"))
        self.assertIn("table must be the index tables() enumerates", out)

    def test_a_row_that_is_not_text_is_refused(self):
        out = self.refuse(dict(table_beleg(), row=2))
        self.assertIn("row must be the header table() takes", out)

    def test_the_two_shapes_are_told_apart_by_their_marks(self):
        self.assertEqual(ingest.shape_of(table_beleg()), "table")
        self.assertEqual(ingest.shape_of(passage_beleg()), "passage")
        self.assertIsNone(ingest.shape_of(dict(table_beleg(), quote=QUOTE)))
        self.assertIsNone(ingest.shape_of({"doc_id": TABLE_DOC}))


# --- 3. the table Beleg: verification ----------------------------------------


class TableVerificationTest(DoorTest):
    def ingest_table(self, beleg: dict | None = None, door=None, extra=None):
        path = Path(self.tmp.name) / "tabelle.jsonl"
        write_jsonl(
            path, [{"text": TABLE_STATEMENT, "belege": [beleg or table_beleg()]}]
        )
        return self.ingest(path, extra if extra is not None else ["--write"], door=door)

    def test_a_table_beleg_verifies_and_is_written_with_its_selector(self):
        code, out = self.ingest_table()
        self.assertEqual(code, 0, out)
        written = self.written_records()[0]["belege"][0]
        self.assertEqual(
            {key: written[key] for key in ("doc_id", "table", "row", "column", "value")},
            {
                "doc_id": TABLE_DOC,
                "table": TABLE_INDEX,
                "row": ROW_ENDO,
                "column": COLUMN_SEX,
                "value": VALUE_ENDO_SEX,
            },
        )
        self.assertEqual(written["printed_pages"], ["341"])
        self.assertEqual(written["work"], "Example (o. J.). Messverfahren im erfundenen Labor")
        self.assertEqual(written["badges"], ["table", "ocr"])
        self.assertEqual(written["verified"]["trace_id"], TRACE)
        self.assertEqual(written["verified"]["pdf_sha256"], TABLE_SHA)
        self.assertEqual(written["verified"]["route"], "ocr")
        self.assertTrue(written["verified"]["ts"].endswith("Z"))
        self.assertNotIn("quote", written)

    def test_a_native_table_carries_the_table_badge_alone(self):
        code, out = self.ingest_table(door=FakeDoor(route="native"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["belege"][0]["badges"], ["table"])

    def test_the_call_asks_table_for_that_one_cell(self):
        door = FakeDoor()
        code, out = self.ingest_table(door=door, extra=[])
        self.assertEqual(code, 0, out)
        tool, args = next((t, a) for t, a in door.calls if t == "table")
        self.assertEqual(
            {key: args[key] for key in ("doc_id", "index", "row", "column")},
            {
                "doc_id": TABLE_DOC,
                "index": TABLE_INDEX,
                "row": ROW_ENDO,
                "column": COLUMN_SEX,
            },
        )
        self.assertEqual(args["trace_id"], TRACE)

    def test_a_value_that_is_not_the_cell_refuses_the_whole_file(self):
        code, out = self.ingest_table(
            table_beleg(value="Probe Blau, Probe Grün, Probe Gelb")
        )
        self.assertEqual(code, 1)
        self.assertIn("the cell is not the recorded value", out)
        self.assertIn("nothing was written", out)
        self.assertFalse(list((self.root / "inbox").glob("ingest_*.jsonl")))

    def test_a_row_that_selects_no_cell_is_refused(self):
        code, out = self.ingest_table(table_beleg(row="Es gibt diese Zeile nicht"))
        self.assertEqual(code, 1)
        self.assertIn("select 0 cells", out)
        self.assertIn(ROW_ENDO, out)  # the report names the table's own rows

    def test_a_row_that_selects_two_cells_is_refused(self):
        # "Verfahren" is in both column headers: an ambiguous selector points
        # at no single cell, and a Beleg is one cell.
        code, out = self.ingest_table(table_beleg(column="Verfahren"))
        self.assertEqual(code, 1)
        self.assertIn("select 2 cells", out)

    def test_printed_pages_that_disagree_are_refused(self):
        code, out = self.ingest_table(table_beleg(printed_pages=["342"]))
        self.assertEqual(code, 1)
        self.assertIn("printed pages disagree", out)

    def test_printed_pages_are_taken_from_the_answer_when_none_are_given(self):
        beleg = table_beleg()
        del beleg["printed_pages"]
        code, out = self.ingest_table(beleg)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written_records()[0]["belege"][0]["printed_pages"], ["341"])

    def test_a_belegwerk_that_refuses_the_call_refuses_the_beleg(self):
        class Refusing(FakeDoor):
            def call(self, tool: str, **args):
                if tool == "table":
                    raise RuntimeError("kein Zugriff")
                return super().call(tool, **args)

        code, out = self.ingest_table(door=Refusing())
        self.assertEqual(code, 1)
        self.assertIn("the Belegwerk refused the call", out)

    def test_a_table_beleg_and_a_passage_beleg_live_on_one_statement(self):
        path = Path(self.tmp.name) / "beides.jsonl"
        write_jsonl(
            path,
            [{"text": TABLE_STATEMENT, "belege": [passage_beleg(), table_beleg()]}],
        )
        code, out = self.ingest(path, ["--write"])
        self.assertEqual(code, 0, out)
        belege = self.written_records()[0]["belege"]
        self.assertEqual(len(belege), 2)
        self.assertIn("quote", belege[0])
        self.assertIn("value", belege[1])

    def test_the_same_cell_twice_is_a_same_span_re_read(self):
        code, out = self.ingest_table()
        self.assertEqual(code, 0, out)
        entered = self.written_records()[0]["id"]
        code, out = self.ingest_table(extra=["--write", "--label", "nochmal"])
        self.assertEqual(code, 0, out)
        self.assertIn(f"the same spans already carry {entered}", out)


# --- 3. the table Beleg: the database ----------------------------------------

ALL_IDS = ["S-1"] + [f"K-{n}" for n in range(1, 9)] + ["Q-1", "Q-2", "Q-3", "R-1", "R-2"]


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class TableStorageTest(unittest.TestCase):
    """One imported database, copied fresh for each test that writes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        master = fixture_sets.build(Path(cls.tmp.name) / "master")
        ids_file = Path(cls.tmp.name) / "ids.txt"
        ids_file.write_text("\n".join(ALL_IDS) + "\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(
                ["--store", str(master), "import-files", "--ids-file", str(ids_file), "--write"]
            )
        assert code == 0, out.getvalue() + err.getvalue()
        cls.master = master

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.where = tempfile.TemporaryDirectory()
        self.addCleanup(self.where.cleanup)
        self.root = Path(self.where.name) / "stores"
        shutil.copytree(self.master, self.root)

    def ingest_table(self, door=None, label: str = "tabelle"):
        path = Path(self.where.name) / f"{label}.jsonl"
        write_jsonl(path, [{"text": TABLE_STATEMENT, "belege": [table_beleg()]}])
        args = argparse.Namespace(
            store=self.root, file=path, by="agent", label=label, write=True, json=False
        )
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ingest.run(args, door=door or FakeDoor())
        return code, out.getvalue() + err.getvalue()

    def drop_the_columns(self) -> None:
        store_module.dolt_script(
            self.root,
            "".join(
                f"ALTER TABLE `belege` DROP COLUMN `{column}`;\n"
                for column in store_module.BELEG_COLUMNS_ADDED
            ),
        )

    def test_a_database_made_before_the_table_beleg_gets_the_columns(self):
        self.drop_the_columns()
        have = store_module.columns_in_information_schema(self.root, "belege")
        self.assertNotIn("cell_value", have)

        code, text = self.ingest_table()
        self.assertEqual(code, 0, text)
        have = store_module.columns_in_information_schema(self.root, "belege")
        for column in store_module.BELEG_COLUMNS_ADDED:
            self.assertIn(column, have)
        self.assertIn("schema: belege.table_index", text)

        messages = [
            row["message"]
            for row in store_module.dolt_rows(
                self.root, "SELECT `message` FROM `dolt_log`", ("message",)
            )
        ]
        self.assertIn(store_module.BELEG_COLUMNS_COMMIT, messages)
        # its own commit, and the act's commit is still the act's
        self.assertTrue(messages[0].startswith("ingest: 1 statements"))

    def test_the_migration_is_idempotent_and_makes_no_second_commit(self):
        before = len(
            store_module.dolt_rows(self.root, "SELECT `message` FROM `dolt_log`", ("message",))
        )
        self.assertEqual(store_module.ensure_beleg_columns(self.root), [])
        after = len(
            store_module.dolt_rows(self.root, "SELECT `message` FROM `dolt_log`", ("message",))
        )
        self.assertEqual(after, before)

    def test_a_table_beleg_round_trips_through_the_database(self):
        code, text = self.ingest_table()
        self.assertEqual(code, 0, text)
        row = store_module.dolt_rows(
            self.root,
            "SELECT " + ", ".join(f"`{c}`" for c in store_module.BELEG_COLUMNS)
            + " FROM `belege` WHERE `statement_id` = 'S-2'",
            store_module.BELEG_COLUMNS,
        )[0]
        self.assertEqual(row["table_index"], TABLE_INDEX)
        self.assertEqual(row["row_header"], ROW_ENDO)
        self.assertEqual(row["column_header"], COLUMN_SEX)
        self.assertEqual(row["cell_value"], VALUE_ENDO_SEX)
        self.assertIsNone(row["quote"])
        self.assertEqual(row["printed_pages"], ["341"])
        self.assertEqual(row["badges"], ["table", "ocr"])
        self.assertEqual(row["pdf_sha256"], TABLE_SHA)

        # and back out through the reader every command uses
        beleg = store_module.load_store(self.root).by_id["S-2"].belege[0]
        self.assertEqual(
            {key: beleg[key] for key in ("doc_id", "table", "row", "column", "value")},
            {
                "doc_id": TABLE_DOC,
                "table": TABLE_INDEX,
                "row": ROW_ENDO,
                "column": COLUMN_SEX,
                "value": VALUE_ENDO_SEX,
            },
        )
        self.assertNotIn("quote", beleg)

    def test_ask_renders_a_table_beleg_as_its_selector_and_value(self):
        code, text = self.ingest_table()
        self.assertEqual(code, 0, text)
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--store", str(self.root), "ask", "Messverfahren", "--full"])
        self.assertEqual(code, 0)
        printed = out.getvalue()
        self.assertIn(
            f"Beleg: Table {TABLE_INDEX}, row {ROW_ENDO}, column {COLUMN_SEX}: "
            f"{VALUE_ENDO_SEX} · Example (o. J.). Messverfahren im erfundenen Labor "
            "· printed pages 341",
            printed,
        )
        self.assertIn(f"doc {TABLE_DOC}", printed)


# --- 3. the table Beleg: the served set --------------------------------------


class SelectDoor(fixture_sets.FakeDoor):
    """The set fixture's door, plus table() — and a knob for a changed cell."""

    def __init__(self, cells=None, **knobs):
        super().__init__(**knobs)
        self.cells = TABLE_CELLS if cells is None else cells

    def call(self, tool: str, **args):
        if tool == "table":
            self.calls.append((tool, dict(args)))
            return FakeDoor(cells=self.cells).table_answer(args)
        return super().call(tool, **args)


class SelectTableTest(unittest.TestCase):
    """A set whose one record rests on a table cell."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = fixture_sets.build(Path(self.tmp.name) / "stores")
        write_jsonl(
            self.root / "inbox" / "inbox_T.jsonl",
            [
                fixture_sets.statement(
                    "T-9",
                    TABLE_STATEMENT,
                    belege=[
                        dict(
                            table_beleg(),
                            work="Example (o. J.). Messverfahren im erfundenen Labor",
                        )
                    ],
                    confidence="hoch",
                )
            ],
        )

    def select(self, door=None, **over):
        args = argparse.Namespace(
            store=self.root, run="batch_40", calibration=False, topic=None,
            skipped=False, latest=False, file=None, ids=["T-9"], status="proposed",
            limit=5, seed=1, not_blind=False, beleg_keys="six", write=True,
        )
        for key, value in over.items():
            setattr(args, key, value)
        out = io.StringIO()
        with redirect_stdout(out):
            code = select_module.run(args, door=door or SelectDoor())
        return code, out.getvalue()

    def served(self, run: str = "batch_40") -> list:
        return [
            json.loads(line)
            for line in (self.root / "checks" / f"task_{run}.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]

    def test_a_table_beleg_is_served_as_its_selector_with_the_table_badge(self):
        code, out = self.select()
        self.assertEqual(code, 0, out)
        beleg = self.served()[0]["belege"][0]
        self.assertEqual(
            beleg["span"],
            f"Tabelle {TABLE_INDEX} · Zeile {ROW_ENDO} · Spalte {COLUMN_SEX}: "
            f"{VALUE_ENDO_SEX}",
        )
        self.assertEqual(beleg["pre_context"], "")
        self.assertEqual(beleg["post_context"], "")
        self.assertEqual(beleg["badges"], ["table", "ocr"])
        self.assertEqual(beleg["printed_pages"], ["341"])
        self.assertEqual(
            beleg["work"], "Example (o. J.). Messverfahren im erfundenen Labor"
        )
        self.assertEqual(sorted(beleg), sorted(select_module.BELEG_KEYS_SIX))

    def test_a_cell_whose_value_has_changed_refuses_the_whole_set(self):
        changed = [dict(cell) for cell in TABLE_CELLS]
        changed[3]["value"] = "Probe Blau Probe Grün"
        code, out = self.select(door=SelectDoor(cells=changed))
        self.assertEqual(code, 1)
        self.assertIn("the cell is not the recorded value", out)
        self.assertIn("did not check out", out)
        self.assertFalse((self.root / "checks" / "task_batch_40.jsonl").exists())

    def test_an_ambiguous_selector_refuses_the_set(self):
        write_jsonl(
            self.root / "inbox" / "inbox_T.jsonl",
            [
                fixture_sets.statement(
                    "T-9",
                    TABLE_STATEMENT,
                    belege=[dict(table_beleg(column="Verfahren"), work="Werk")],
                    confidence="hoch",
                )
            ],
        )
        code, out = self.select()
        self.assertEqual(code, 1)
        self.assertIn("expected exactly one", out)

    def test_the_nine_key_shape_carries_the_cells_pdf_page(self):
        code, out = self.select(beleg_keys="nine")
        self.assertEqual(code, 0, out)
        beleg = self.served()[0]["belege"][0]
        self.assertEqual(beleg["pdf_page"], 18)  # page index 17, one-based
        self.assertIsNone(beleg["paper_id"])
        self.assertIsNone(beleg["geometry"])


if __name__ == "__main__":
    unittest.main()
