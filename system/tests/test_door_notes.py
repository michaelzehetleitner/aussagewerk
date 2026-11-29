"""Tests for "show me the notes" (system/door/notes.py) and its command line."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import cli, notes, store  # noqa: E402


def run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(argv)
    return code, out.getvalue()


class NotesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")
        self.store = store.load_store(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # --- the notes themselves -----------------------------------------------

    def test_only_rulings_that_carry_a_note_are_listed(self):
        entries = notes.sitting_notes(self.store)
        self.assertEqual([e["id"] for e in entries], ["X-1", "GONE-1"])  # S-1's note is null

    def test_a_note_is_joined_with_its_statement_text_and_current_status(self):
        entry = notes.sitting_notes(self.store)[0]
        self.assertEqual(entry["id"], "X-1")
        self.assertEqual(entry["text"], self.store.by_id["X-1"].text)
        self.assertEqual(entry["status"], "proposed")
        self.assertEqual(entry["home"], "inbox/inbox_X.jsonl")

    def test_the_sitting_the_response_and_the_timestamp_travel_with_the_note(self):
        entry = notes.sitting_notes(self.store)[0]
        self.assertEqual(entry["run"], "sitting_01")
        self.assertEqual(entry["file"], "checks/rulings_sitting_01.jsonl")
        self.assertEqual(entry["response"], "ja")
        self.assertEqual(entry["ts"], "2026-08-31T11:20:03.246559Z")

    def test_a_note_whose_statement_is_missing_is_reported_not_hidden(self):
        entry = next(e for e in notes.sitting_notes(self.store) if e["id"] == "GONE-1")
        self.assertFalse(entry["found"])
        self.assertIsNone(entry["home"])
        body = "\n".join(notes.render_sitting_note(entry))
        self.assertIn("NOT FOUND in any home file", body)

    def test_the_note_wording_is_kept(self):
        entry = notes.sitting_notes(self.store)[0]
        self.assertEqual(entry["note"], "Interessant. TODO: weiterverfolgen.")

    def test_filter_by_sitting_and_by_statement(self):
        self.assertEqual(len(notes.sitting_notes(self.store, run="sitting_01")), 2)
        self.assertEqual(len(notes.sitting_notes(self.store, run="keine_sitzung")), 0)
        self.assertEqual(
            [e["id"] for e in notes.sitting_notes(self.store, statement_id="X-1")], ["X-1"]
        )

    # --- record notes -------------------------------------------------------

    def test_record_notes_are_marked_as_record_notes(self):
        entries = notes.record_notes(self.store, "X-1")
        self.assertEqual([e["field"] for e in entries], ["note"])
        self.assertEqual(entries[0]["kind"], "record note")

    def test_all_record_notes_covers_note_and_status_note(self):
        entries = notes.all_record_notes(self.store)
        self.assertEqual(
            sorted((e["id"], e["field"]) for e in entries),
            [("S-1", "status_note"), ("X-1", "note")],
        )

    # --- the command line ---------------------------------------------------

    def test_cli_lists_the_sitting_and_the_joined_statement(self):
        code, out = run_cli(["--store", str(self.root), "notes"])
        self.assertEqual(code, 0)
        self.assertIn("=== sitting sitting_01 · checks/rulings_sitting_01.jsonl", out)
        self.assertIn("X-1 · ja · 2026-08-31T11:20:03.246559Z", out)
        self.assertIn(self.store.by_id["X-1"].text, out)
        self.assertIn("Interessant. TODO: weiterverfolgen.", out)
        self.assertIn("record note (note) on X-1", out)
        self.assertIn("NOT FOUND in any home file", out)
        self.assertIn("2 notes from 1 sitting", out)
        self.assertIn("1 without a statement in this store", out)

    def test_cli_records_lists_the_notes_on_the_records(self):
        code, out = run_cli(["--store", str(self.root), "notes", "--records"])
        self.assertEqual(code, 0)
        self.assertIn("record note (status_note) on S-1", out)
        self.assertIn("record note (note) on X-1", out)
        self.assertIn("2 record notes", out)

    def test_cli_id_filter(self):
        code, out = run_cli(["--store", str(self.root), "notes", "--id", "X-1"])
        self.assertEqual(code, 0)
        self.assertIn("X-1 · ja", out)
        self.assertNotIn("GONE-1", out)

    def test_cli_json_carries_the_join_and_the_record_notes(self):
        code, out = run_cli(["--store", str(self.root), "notes", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        kinds = {row["kind"] for row in payload}
        self.assertEqual(kinds, {"sitting note", "record note"})
        gone = next(row for row in payload if row["id"] == "GONE-1")
        self.assertFalse(gone["found"])
        self.assertIsNone(gone["text"])

    def test_cli_says_so_when_there_is_no_note(self):
        code, out = run_cli(["--store", str(self.root), "notes", "--id", "S-4"])
        self.assertEqual(code, 0)
        self.assertIn("no notes for S-4", out)

    def test_cli_falls_back_to_the_record_note_when_no_sitting_left_one(self):
        # S-1 was ruled skip with no note, but its record carries a status_note.
        code, out = run_cli(["--store", str(self.root), "notes", "--id", "S-1"])
        self.assertEqual(code, 0)
        self.assertIn("record note (status_note) on S-1", out)
        self.assertIn("no note from a sitting on S-1 · 1 record notes", out)

    def test_cli_unknown_sitting_exits_1_and_names_the_sittings(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()):
            stderr, sys.stderr = sys.stderr, err
            try:
                code = cli.main(["--store", str(self.root), "notes", "--run", "batch_99"])
            finally:
                sys.stderr = stderr
        self.assertEqual(code, 1)
        self.assertIn("sitting_01", err.getvalue())

    def test_cli_run_filter_accepts_the_file_name_too(self):
        code, out = run_cli(
            ["--store", str(self.root), "notes", "--run", "rulings_sitting_01.jsonl"]
        )
        self.assertEqual(code, 0)
        self.assertIn("X-1 · ja", out)

    def test_run_and_records_do_not_combine(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()):
            stderr, sys.stderr = sys.stderr, err
            try:
                code = cli.main(
                    ["--store", str(self.root), "notes", "--run", "sitting_01", "--records"]
                )
            finally:
                sys.stderr = stderr
        self.assertEqual(code, 1)
        self.assertIn("do not combine", err.getvalue())

    def test_notes_write_nothing(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        run_cli(["--store", str(self.root), "notes"])
        run_cli(["--store", str(self.root), "notes", "--records"])
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
