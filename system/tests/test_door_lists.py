"""Tests for a list, its answers file and Ingest from a list (door/lists.py, ingest --answers).

The store is the small one of test_door_ingest.py, and the Belegwerk the same
fake door: nothing here reaches the network.  S-1 is attested and S-2
proposed, so both may support a new statement; S-3 is parked and may not.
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

from door import ingest, lists, waiting  # noqa: E402
from door.store import StoreError  # noqa: E402

import test_door_ingest as base  # noqa: E402


def draft(label: str, text: str, belege: int = 2, similar=("S-1", "S-2"), **extra) -> dict:
    record = {
        "text": text,
        "belege": [base.beleg(30000 + 200 * n, 30100 + 200 * n) for n in range(belege)],
        "label": label,
        "proposed": "agent_text",
        "assessment": "Steht so im Text.",
        "similar": [{"id": sid, "mark": "near"} for sid in similar],
    }
    record.update(extra)
    return record


def note_text(records: list) -> str:
    block = "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
    return f"# Vorschläge zu Kapitel 32\n\nProsa für den Eigentümer.\n\n```jsonl\n{block}\n```\n"


class ListTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        (self.root / "waiting").mkdir()
        self.drafts = [
            draft("M23", "Vereinsmitglieder ärgern sich, wenn ein Mitglied die Beete zertritt."),
            draft("Z1", "Es gibt Unwetter, die zum Abdecken zwingen.", belege=1),
            draft("Z2", "Ein später Hagelschauer ist ein solches Unwetter.", belege=0,
                  similar=("S-1",)),
        ]
        self.list_path = self.root / "waiting" / "kapitel32.md"
        self.list_path.write_text(note_text(self.drafts), encoding="utf-8")
        self.answers = lists.answers_path(self.list_path)
        self.by_label = {d["label"]: d for d in self.drafts}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def mark(self, label: str, **answer) -> dict:
        answer = {"label": label, "enter": True, **answer}
        return lists.append_answer(self.answers, answer, self.by_label)

    def ingest(self, extra: list[str]) -> tuple[int, str]:
        """The command line as cli.py builds it: --store, then register()."""
        parser = argparse.ArgumentParser(prog="aussagewerk")
        parser.add_argument("--store", type=Path, default=self.root)
        ingest.register(parser.add_subparsers(dest="command", required=True))
        args = parser.parse_args(["ingest", str(self.list_path)] + extra)
        out = io.StringIO()
        with redirect_stdout(out):
            code = ingest.run(args, door=base.FakeDoor())
        return code, out.getvalue()

    def enter(self) -> tuple[int, str]:
        """What an agent does on Owner's instruction: the dry run, then --write with its state."""
        code, out = self.ingest(["--answers", "--by", "mz", "--json"])
        state = json.loads(out)["list_state"]
        return self.ingest(
            ["--answers", "--by", "mz", "--write", "--expected-state", json.dumps(state)]
        )

    def written(self) -> list:
        files = sorted((self.root / "inbox").glob("ingest_*.jsonl"))
        return [
            json.loads(line)
            for path in files
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    # --- the list keys and the answers file ---------------------------------

    def test_the_list_keys_are_checked_for_shape(self):
        bad = {"label": "M 1", "proposed": "vielleicht", "similar": [{"id": "S-1", "mark": "gleich"}]}
        problems = lists.check_list_fields(bad, 3)
        self.assertEqual(len(problems), 3, problems)

    def test_an_answer_on_what_the_werkbank_did_not_show_is_refused(self):
        with self.assertRaises(StoreError):
            self.mark("M99")
        with self.assertRaises(StoreError):
            self.mark("Z1", belege=[2])  # Z1 has one Beleg
        with self.assertRaises(StoreError):
            self.mark("Z1", similar=["S-7"])  # not among Z1's similar statements
        self.assertFalse(self.answers.exists())

    def test_the_latest_answer_per_label_counts(self):
        self.mark("M23", belege=[1])
        self.mark("M23", enter=False)
        latest, problems = lists.read_answers(self.answers, self.by_label)
        self.assertEqual(problems, [])
        self.assertFalse(latest["M23"]["enter"])
        self.assertEqual(len(self.answers.read_text(encoding="utf-8").splitlines()), 2)

    def test_the_waiting_room_read_knows_an_answers_file(self):
        self.assertEqual(waiting.kind_of(self.answers), waiting.ANSWERS)

    # --- Ingest from a list ---------------------------------------------------

    def test_a_say_so_is_mz_s(self):
        self.mark("M23", belege=[1])
        with self.assertRaises(StoreError):
            self.ingest(["--answers"])  # --by agent is the default

    def test_a_list_waits_in_the_waiting_room(self):
        outside = Path(self.tmp.name) / "kapitel32.md"
        outside.write_text(self.list_path.read_text(encoding="utf-8"), encoding="utf-8")
        self.list_path = outside
        with self.assertRaises(StoreError):
            self.ingest(["--answers", "--by", "mz"])

    def test_a_dry_run_names_what_would_enter_and_writes_nothing(self):
        self.mark("M23", belege=[2], similar=["S-2"])
        self.mark("Z1", enter=False)
        before = base.snapshot(self.root)
        code, out = self.ingest(["--answers", "--by", "mz"])
        self.assertEqual(code, 0, out)
        self.assertIn("to enter now      : M23", out)
        self.assertIn("marked not to     : Z1", out)
        self.assertIn("no answer yet     : Z2", out)
        self.assertEqual(base.snapshot(self.root), before)

    def test_what_mz_marked_enters_as_his_and_nothing_else(self):
        self.mark("M23", belege=[2], similar=["S-2"], note="Die Beete des Vereins sind meine Lesart.")
        code, out = self.enter()
        self.assertEqual(code, 0, out)
        [record] = self.written()
        self.assertEqual(record["status"], "attested")
        self.assertEqual(record["statement_author"], "mz")
        self.assertEqual([b["text_start"] for b in record["belege"]], [30200])
        self.assertEqual(record["statement_links"], [{"type": "supports", "target": "S-2"}])
        self.assertIn("list kapitel32.md, draft M23", record["origin"])
        for key in lists.LIST_KEYS:
            self.assertNotIn(key, record)
        rulings = (self.root / "checks").glob("rulings_door_*.jsonl")
        notes = [json.loads(line)["note"] for path in rulings for line in path.read_text("utf-8").splitlines()]
        self.assertEqual(notes, ["Die Beete des Vereins sind meine Lesart."])

    def test_the_list_records_what_entered_and_waits_for_the_rest(self):
        self.mark("M23", belege=[1])
        code, out = self.enter()
        self.assertEqual(code, 0, out)
        self.assertTrue(self.list_path.exists(), "two drafts still wait")
        self.assertFalse(self.answers.exists(), "an applied answers file leaves the room")
        self.assertEqual(len(list((self.root / "harvested").glob("kapitel32.answers.*.jsonl"))), 1)
        entered = lists.entered_labels(self.list_path)
        self.assertEqual(list(entered), ["M23"])

        # A second say-so enters the rest and never M23 again; the list follows.
        self.mark("Z1", belege=[1])
        self.mark("Z2", similar=["S-1"])
        code, out = self.enter()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.written()), 3)
        self.assertFalse(self.list_path.exists())
        self.assertTrue((self.root / "harvested" / "kapitel32.md").exists())

    def test_supporting_statements_alone_make_an_attested_statement(self):
        self.mark("Z2", similar=["S-1"])
        code, out = self.enter()
        self.assertEqual(code, 0, out)
        [record] = self.written()
        self.assertEqual(record["status"], "attested")
        self.assertFalse(record["no_support_found"])

    def test_a_parked_statement_supports_nothing(self):
        record = draft("Z9", "Ein Satz.", similar=("S-3",))
        self.list_path.write_text(note_text([record]), encoding="utf-8")
        self.by_label = {"Z9": record}
        self.mark("Z9", belege=[1], similar=["S-3"])
        code, out = self.enter()
        self.assertEqual(code, 1)
        self.assertIn("supports names S-3", out)
        self.assertTrue(self.answers.exists(), "a refusal moves nothing")

    def test_a_plain_ingest_ignores_the_list_keys(self):
        code, out = self.ingest(["--by", "mz"])
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
