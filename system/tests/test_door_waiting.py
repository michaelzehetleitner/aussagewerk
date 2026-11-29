"""`waiting`: what waits in the waiting room, read as written (door/waiting.py)."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import cli, store, waiting  # noqa: E402

BELEG = {
    "doc_id": "zot_a",
    "text_start": 20492,
    "text_end": 20724,
    "quote": "Wenn eine Messreihe stabil bleibt, nennen wir sie wiederholbar.",
}
RECORD = {
    "text": "Eine stabile Messreihe ist eine wiederholbare Messreihe.",
    "text_lang": "de",
    "kind": "definition",
    "belege": [dict(BELEG, printed_pages=["419"])],
}

# The kinds of file the real waiting room holds, and the ways they go wrong.
NOTE = f"""Belegwerk-Thread 20260925-abc · brief version 2

## Decisions in force

- nothing here is a record

# Erfundene Messreihen

Prose for the owner, with a code block that is no record:

```python
print("not a record")
```

```jsonl
{json.dumps(RECORD, ensure_ascii=False)}

{{"text": "broken", "belege": [
["a list", "not an object"]
```
"""

NO_H1 = """## Decisions in force

```jsonl
{"text": "Ein Satz.", "belege": []}
```
"""

TWO_BLOCKS = """# Zwei Blöcke

```jsonl
{"text": "Erster.", "belege": []}
```

```jsonl
{"text": "Zweiter.", "belege": []}
```
"""

UNCLOSED = """# Offen

~~~jsonl
{"text": "Nie geschlossen.", "belege": []}
"""

NO_BLOCK = "# Nur Prosa\n\nKein Block.\n"


def build(root: Path) -> Path:
    fixture_store.build(root)
    room = root / "waiting"
    room.mkdir()
    files = {
        "dominanz-20260925.md": NOTE,
        "no-h1-20260925.md": NO_H1,
        "two-blocks-20260925.md": TWO_BLOCKS,
        "unclosed-20260925.md": UNCLOSED,
        "no-block-20260925.md": NO_BLOCK,
        "mz-saetze-20260925.jsonl": json.dumps(RECORD, ensure_ascii=False) + "\n\nnot json\n",
        "beleg-add-s-1-20260915.jsonl": json.dumps(BELEG, ensure_ascii=False) + "\n",
        "beleg-add-s5-gartenbilanz-20260915.jsonl": json.dumps(BELEG) + "\n" + json.dumps(BELEG) + "\n",
        "beleg-add-regen-2020-s1-s5-s99-20260915.jsonl": json.dumps(BELEG) + "\n",
        "beleg-add-nobody-20260915.jsonl": json.dumps(BELEG) + "\n",
        "empty-20260925.jsonl": "\n",
        "readme.txt": "not a note\n",
        ".DS_Store": "hidden\n",
    }
    for name, text in files.items():
        (room / name).write_text(text, encoding="utf-8")
    return root


def run(root: Path, *words: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--store", str(root), "waiting", *words])
    return code, out.getvalue(), err.getvalue()


def answer(root: Path, *words: str) -> dict:
    code, out, err = run(root, *words, "--json")
    assert code == 0, out + err
    return json.loads(out)


def fingerprint(root: Path) -> dict:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


class WaitingRoomTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = build(Path(self.tmp.name) / "stores")

    def note(self, name: str) -> dict:
        listed = answer(self.root, "list")["notes"]
        found = [note for note in listed if note["name"] == name]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def test_the_list_names_every_file_by_name_and_skips_hidden_ones(self):
        listed = answer(self.root, "list")
        self.assertEqual(listed["waiting_room"], "waiting")
        names = [note["name"] for note in listed["notes"]]
        self.assertEqual(names, sorted(names))
        self.assertNotIn(".DS_Store", names)
        self.assertEqual(len(names), 12)

    def test_the_kind_is_read_off_the_name(self):
        kinds = {note["name"]: note["kind"] for note in answer(self.root, "list")["notes"]}
        self.assertEqual(kinds["dominanz-20260925.md"], "harvest_note")
        self.assertEqual(kinds["mz-saetze-20260925.jsonl"], "ingestion_file")
        self.assertEqual(kinds["beleg-add-s-1-20260915.jsonl"], "beleg_add")
        self.assertEqual(kinds["readme.txt"], "other")

    def test_a_note_counts_the_lines_of_its_block_and_names_its_title(self):
        note = self.note("dominanz-20260925.md")
        # The level-1 heading, not the earlier level-2 one; the python block
        # is prose; the blank line is no record; two lines are unreadable.
        self.assertEqual(note["title"], "Erfundene Messreihen")
        self.assertEqual((note["records"], note["unreadable"]), (3, 2))
        self.assertEqual(note["problems"], [])
        self.assertIsNone(note["statement_ids"])
        self.assertEqual(self.note("no-h1-20260925.md")["title"], "Decisions in force")

    def test_show_gives_the_records_exactly_as_written_with_their_line_numbers(self):
        shown = answer(self.root, "show", "dominanz-20260925.md")
        first, broken, listed = shown["records"]
        self.assertEqual(first, {"line": 16, "record": RECORD, "problems": [], "text": None})
        self.assertEqual(broken["line"], 18)
        self.assertIsNone(broken["record"])
        self.assertTrue(broken["problems"][0].startswith("not JSON ("))
        self.assertEqual(broken["text"], '{"text": "broken", "belege": [')
        self.assertEqual(
            listed,
            {
                "line": 19,
                "record": None,
                "problems": ["not an object — one record per line"],
                "text": '["a list", "not an object"]',
            },
        )

    def test_a_note_ingest_would_refuse_is_shown_with_its_problem(self):
        two = answer(self.root, "show", "two-blocks-20260925.md")
        self.assertEqual([item["record"]["text"] for item in two["records"]], ["Erster.", "Zweiter."])
        self.assertEqual(
            two["problems"],
            ["2 ```jsonl blocks (opened on lines 3, 7); ingest takes a note with exactly one"],
        )
        unclosed = answer(self.root, "show", "unclosed-20260925.md")
        self.assertEqual(unclosed["records"], [])
        self.assertIn("opened on line 3 and is never closed", unclosed["problems"][0])
        self.assertEqual(unclosed["title"], "Offen")
        bare = answer(self.root, "show", "no-block-20260925.md")
        self.assertEqual(bare["problems"], ["no ```jsonl block: nothing in this note is a record"])
        self.assertEqual(answer(self.root, "show", "empty-20260925.jsonl")["problems"], ["no records"])

    def test_an_ingestion_file_reads_every_line(self):
        shown = answer(self.root, "show", "mz-saetze-20260925.jsonl")
        self.assertEqual([item["line"] for item in shown["records"]], [1, 3])
        self.assertEqual(shown["records"][0]["record"], RECORD)
        self.assertEqual(shown["records"][1]["text"], "not json")
        self.assertIsNone(shown["title"])

    def test_a_beleg_add_file_names_the_statements_of_this_store_it_is_for(self):
        self.assertEqual(self.note("beleg-add-s-1-20260915.jsonl")["statement_ids"], ["S-1"])
        self.assertEqual(
            self.note("beleg-add-s5-gartenbilanz-20260915.jsonl")["statement_ids"], ["S-5"]
        )
        # REGEN-2020 and S-99 are read from the name and are no statement here.
        several = self.note("beleg-add-regen-2020-s1-s5-s99-20260915.jsonl")
        self.assertEqual(several["statement_ids"], ["S-1", "S-5"])
        self.assertEqual(several["problems"], [])
        nobody = self.note("beleg-add-nobody-20260915.jsonl")
        self.assertEqual(nobody["statement_ids"], [])
        self.assertEqual(nobody["problems"], ["the file name names no statement of this store"])
        shown = answer(self.root, "show", "beleg-add-s-1-20260915.jsonl")
        self.assertEqual(shown["records"], [{"line": 1, "record": BELEG, "problems": [], "text": None}])

    def test_the_ids_a_beleg_add_name_may_carry(self):
        self.assertEqual(waiting.candidate_ids("beleg-add-s-456-20260915.jsonl"), ["S-456"])
        self.assertEqual(waiting.candidate_ids("beleg-add-q2-017-20260915.jsonl"), ["Q2-017"])
        self.assertEqual(
            waiting.candidate_ids("beleg-add-s73-gartenbilanz-20260915.jsonl"), ["S-73"]
        )
        self.assertEqual(
            waiting.candidate_ids("beleg-add-regen-2020-s129-s130-20260915.jsonl"),
            ["REGEN-2020", "S-129", "S-130"],
        )

    def test_something_that_is_no_note_is_listed_and_not_read(self):
        other = answer(self.root, "show", "readme.txt")
        self.assertEqual((other["kind"], other["records"]), ("other", []))
        self.assertIn("nothing in it is read", other["problems"][0])

    def test_show_takes_the_name_without_its_suffix_and_nothing_outside_the_room(self):
        self.assertEqual(answer(self.root, "show", "dominanz-20260925")["name"], "dominanz-20260925.md")
        code, _, err = run(self.root, "show", "nowhere")
        self.assertEqual(code, 1)
        self.assertIn("no note 'nowhere' in the waiting room", err)
        for outside in ("../schema.json", "waiting/dominanz-20260925.md", ".."):
            code, _, err = run(self.root, "show", outside)
            self.assertEqual(code, 1, outside)
            self.assertIn("without a directory", err)

    def test_the_text_says_nothing_was_checked(self):
        code, out, _ = run(self.root, "show", "dominanz-20260925.md")
        self.assertEqual(code, 0)
        self.assertIn("read as written; nothing here is checked against the Belegwerk", out)
        self.assertIn("line 16 · Eine stabile Messreihe ist eine wiederholbare Messreihe.", out)
        self.assertIn("Beleg zot_a @ 20492–20724 · printed pages 419", out)
        code, out, _ = run(self.root, "list")
        self.assertEqual(code, 0)
        self.assertIn("12 files in the waiting room", out)
        self.assertIn("beleg-add-s-1-20260915.jsonl · Beleg file for beleg add · 1 record · for S-1", out)

    def test_a_store_without_a_waiting_room_lists_nothing(self):
        shutil.rmtree(self.root / "waiting")
        self.assertEqual(answer(self.root, "list"), {"waiting_room": "waiting", "notes": []})

    def test_reading_writes_nothing(self):
        before = fingerprint(self.root)
        answer(self.root, "list")
        for note in answer(self.root, "list")["notes"]:
            answer(self.root, "show", note["name"])
        self.assertEqual(fingerprint(self.root), before)


@unittest.skipUnless(shutil.which(store.DOLT) is not None, f"no dolt binary at {store.DOLT}")
class WaitingRoomDoltTest(unittest.TestCase):
    """Over the database the ids are looked up in one call, and nothing is committed."""

    def test_the_ids_come_from_the_database_in_one_call(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = build(Path(temporary) / "stores")
            ids = Path(temporary) / "ids.txt"
            ids.write_text("S-1\nS-5\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = cli.main(["--store", str(root), "import-files", "--ids-file", str(ids), "--write"])
            self.assertEqual(code, 0)
            log = "SELECT COUNT(*) AS `n` FROM `dolt_log`"
            before = store.dolt_rows(root, log, ("n",))
            calls = []
            real = store.dolt

            def counted(*args, **kwargs):
                calls.append(args[1][:2])
                return real(*args, **kwargs)

            store.dolt = counted
            try:
                listed = answer(root, "list")
            finally:
                store.dolt = real
            self.assertEqual(len(calls), 1)
            by_name = {note["name"]: note for note in listed["notes"]}
            self.assertEqual(
                by_name["beleg-add-regen-2020-s1-s5-s99-20260915.jsonl"]["statement_ids"],
                ["S-1", "S-5"],
            )
            self.assertEqual(store.dolt_rows(root, log, ("n",)), before)


if __name__ == "__main__":
    unittest.main()
