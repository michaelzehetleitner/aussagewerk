"""Owner's alternative to a draft (door/waiting_alternatives.py): the record, the guard, status, entry.

The small store and fake Belegwerk of test_door_ingest.py; the list of
test_door_lists.py (M23 with two Belege, Z1, Z2).  Nothing reaches the network.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import ingest, lists, waiting_alternatives, waiting_wordings  # noqa: E402
from door.waiting_revision import read_list_state, revise_waiting_list  # noqa: E402
from door.waiting_submission import read_waiting_status  # noqa: E402

import test_door_ingest as base  # noqa: E402
from test_door_lists import draft, note_text  # noqa: E402

ALT = "Wer ein Beet des Vereins zertritt, verärgert die anderen Mitglieder."


class AlternativeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        (self.root / "waiting").mkdir()
        m23 = draft("M23", "Vereinsmitglieder ärgern sich, wenn ein Mitglied die Beete zertritt.",
                    origin="Thread Gartenbau, 2026-09-30")
        self.drafts = [m23, draft("Z1", "Es gibt Unwetter.", belege=1)]
        self.list_path = self.root / "waiting" / "kapitel32.md"
        self.list_path.write_text(note_text(self.drafts), encoding="utf-8")

    def add(self, of="M23", based_on=1, text=ALT, **extra) -> dict:
        return waiting_alternatives.add_alternative(self.root, "kapitel32", of, based_on, text, **extra)

    def status(self) -> dict:
        result = read_waiting_status(self.root, self.list_path.name)
        self.assertTrue(result["ok"], result)
        return {d["label"]: d for d in result["drafts"]}

    def records(self) -> dict:
        rows, problems = ingest.read_ingestion_file(self.list_path)
        self.assertEqual(problems, [])
        return {record["label"]: record for _, record in rows}

    def by_label(self) -> dict:
        return self.records()

    def mark(self, label, **answer):
        return lists.append_answer(
            lists.answers_path(self.list_path), {"label": label, "enter": True, **answer},
            self.by_label(),
        )

    def enter(self) -> dict:
        state = read_list_state(self.list_path)
        return ingest.enter_list(self.root, self.list_path, expected_state=state,
                                 doors=base.FakeDoor)

    def written(self) -> list:
        return [
            json.loads(line)
            for path in sorted((self.root / "inbox").glob("ingest_*.jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]

    # --- the record ---------------------------------------------------------------

    def test_an_alternative_is_a_new_draft_in_the_block_with_the_original_s_belege(self):
        state = read_list_state(self.list_path)
        result = self.add()
        self.assertEqual(result["state"], "written", result)
        self.assertEqual(result["label"], "M23-alt1")
        after = read_list_state(self.list_path)
        self.assertEqual(after["revision"], state["revision"] + 1)
        records = self.records()
        original, alternative = records["M23"], records["M23-alt1"]
        self.assertEqual(original, self.drafts[0], "the original stays as it was")
        self.assertEqual(alternative["text"], ALT)
        self.assertEqual(alternative["proposed"], "mz")
        self.assertEqual(alternative["belege"], original["belege"])
        self.assertEqual(alternative["similar"], original["similar"])
        self.assertEqual(alternative["alternative_of"]["label"], "M23")
        self.assertEqual(alternative["alternative_of"]["wording"], 1)
        self.assertIn("alternative to draft M23, Fassung 1, made at the Werkbank", alternative["origin"])
        self.assertTrue(alternative["origin"].startswith("Thread Gartenbau, 2026-09-30; "))

    def test_labels_count_on_and_an_alternative_to_an_alternative_keeps_the_base(self):
        self.assertEqual(self.add()["label"], "M23-alt1")
        self.assertEqual(self.add(text=ALT + " Zwei.")["label"], "M23-alt2")
        third = self.add(of="M23-alt1", text=ALT + " Drei.")
        self.assertEqual(third["label"], "M23-alt3")
        self.assertEqual(self.records()["M23-alt3"]["alternative_of"]["label"], "M23-alt1")

    def test_a_long_label_is_cut_to_keep_forty_characters(self):
        long = "rhubarb-display-at-the-village-market-xx"
        self.assertEqual(len(long), 40)
        self.list_path.write_text(note_text([draft(long, "Ein Satz.")]), encoding="utf-8")
        result = self.add(of=long)
        self.assertEqual(result["state"], "written", result)
        self.assertLessEqual(len(result["label"]), 40)
        self.assertTrue(result["label"].endswith("-alt1"))

    # --- the guard ----------------------------------------------------------------

    def test_an_alternative_on_an_outdated_fassung_is_refused_with_the_newer_one(self):
        waiting_wordings.reword_draft(self.root, {
            "name": "kapitel32", "label": "M23", "based_on": 1, "text": "Neue Fassung.",
            "by": "mz", "where": "werkbank",
        }, write=True)
        before = self.list_path.read_bytes()
        result = self.add(based_on=1)
        self.assertEqual(result["state"], "conflict")
        self.assertEqual((result["current"]["wording"], result["current"]["text"]), (2, "Neue Fassung."))
        self.assertEqual(self.list_path.read_bytes(), before)
        self.assertEqual(self.add(based_on=2)["state"], "written")
        self.assertEqual(self.records()["M23-alt1"]["alternative_of"]["wording"], 2)

    def test_refusals_write_nothing(self):
        before = self.list_path.read_bytes()
        cases = [
            (dict(text=self.drafts[0]["text"]), "refused"),
            (dict(of="Q9"), "missing"),
            (dict(text="  "), "invalid"),
            (dict(based_on=0), "invalid"),
            (dict(text_lang="fr"), "invalid"),
        ]
        for changes, state in cases:
            with self.subTest(changes=changes):
                self.assertEqual(self.add(**changes)["state"], state)
        revise_waiting_list(self.root, {
            "name": "kapitel32", "expected_state": read_list_state(self.list_path),
            "close": [{"label": "Z1", "reason": "Auf Owners Wort geschlossen."}],
        }, write=True, door=base.FakeDoor())
        self.assertEqual(self.add(of="Z1")["state"], "refused")
        (self.root / "harvested").mkdir()
        self.list_path.rename(self.root / "harvested" / self.list_path.name)
        self.assertEqual(self.add()["state"], "refused")
        self.assertNotEqual(before, b"")

    def test_an_entered_draft_takes_no_alternative(self):
        self.mark("M23", belege=[1])
        self.assertEqual(self.enter()["state"], "entered")
        self.assertEqual(self.add()["state"], "refused")

    # --- status ---------------------------------------------------------------------

    def test_status_names_the_alternative_and_its_origin(self):
        self.add()
        drafts = self.status()
        self.assertEqual(drafts["M23"]["alternatives"], ["M23-alt1"])
        self.assertIsNone(drafts["M23"]["alternative_of"])
        alternative = drafts["M23-alt1"]
        self.assertEqual(alternative["alternative_of"]["label"], "M23")
        first = alternative["wordings"][0]
        self.assertEqual((first["by"], first["where"]), ("mz", "werkbank"))
        self.assertEqual(first["at"], alternative["alternative_of"]["at"])
        self.assertEqual(alternative["state"], "unreviewed", "an alternative starts without marks")

    def test_an_alternative_has_its_own_fassungen(self):
        self.add()
        result = waiting_wordings.reword_draft(self.root, {
            "name": "kapitel32", "label": "M23-alt1", "based_on": 1, "text": ALT + " Neu.",
            "by": "mz", "where": "werkbank",
        }, write=True)
        self.assertEqual(result["state"], "written", result)
        drafts = self.status()
        self.assertEqual(drafts["M23-alt1"]["wording"], 2)
        self.assertEqual(drafts["M23"]["wording"], 1)

    # --- entry ------------------------------------------------------------------------

    def test_both_marked_enter_as_two_statements_with_the_block_s_belege(self):
        self.add()
        self.mark("M23", belege=[1], similar=["S-2"], note="Blocknotiz.")
        # An answer made the old way, before the block, with marks of its own:
        self.mark("M23-alt1", belege=[2], similar=[], note="Eigene Notiz.")
        result = self.enter()
        self.assertEqual(result["state"], "entered", result)
        self.assertEqual([e["label"] for e in result["entered"]], ["M23", "M23-alt1"])
        original, alternative = self.written()
        self.assertEqual(original["text"], self.drafts[0]["text"])
        self.assertEqual(alternative["text"], ALT)
        self.assertEqual([b["text_start"] for b in original["belege"]], [30000])
        self.assertEqual([b["text_start"] for b in alternative["belege"]], [30000],
                         "the alternative's Beleg marks are its original's")
        self.assertEqual(alternative["statement_links"], [{"type": "supports", "target": "S-2"}])
        self.assertIn("alternative to draft M23, Fassung 1", alternative["origin"])
        self.assertIn("list kapitel32.md, draft M23-alt1, Fassung 1", alternative["origin"])
        self.assertNotIn("alternative_of", alternative)
        self.assertEqual(alternative["statement_author"], "mz")

    def test_status_shows_the_block_s_marks_for_an_alternative(self):
        self.add()
        self.mark("M23", belege=[1], similar=["S-2"], note="Blocknotiz.", enter=False)
        self.mark("M23-alt1", belege=[2], note="Eigene Notiz.")
        drafts = self.status()
        answer = drafts["M23-alt1"]["answer"]
        self.assertEqual((answer["belege"], answer["similar"], answer["note"], answer["enter"]),
                         ([1], ["S-2"], "Blocknotiz.", True))
        self.assertEqual(drafts["M23-alt1"]["marks_from"], "M23")
        self.assertIsNone(drafts["M23"]["marks_from"])

    def test_once_the_original_has_entered_the_alternative_stands_alone(self):
        self.add()
        self.mark("M23", belege=[1])
        self.assertEqual(self.enter()["state"], "entered")
        self.mark("M23-alt1", belege=[2])
        result = self.enter()
        self.assertEqual([e["label"] for e in result["entered"]], ["M23-alt1"])
        self.assertEqual([b["text_start"] for b in self.written()[1]["belege"]], [30200])
        self.assertIsNone(self.status()["M23-alt1"]["marks_from"])

    def test_a_block_s_answers_are_written_together_or_not_at_all(self):
        self.add()
        path = lists.answers_path(self.list_path)
        written = lists.append_answers(path, [
            {"label": "M23", "enter": False, "belege": [1], "wording": 1},
            {"label": "M23-alt1", "enter": True, "belege": [1], "wording": 1},
        ], self.by_label())
        self.assertEqual([w["label"] for w in written], ["M23", "M23-alt1"])
        with self.assertRaises(Exception):
            lists.append_answers(path, [
                {"label": "M23", "enter": True, "belege": [1]},
                {"label": "M23-alt1", "enter": True, "belege": [9]},
            ], self.by_label())
        self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 2)

    def test_marking_the_original_enters_no_alternative(self):
        self.add()
        self.mark("M23", belege=[1])
        result = self.enter()
        self.assertEqual([e["label"] for e in result["entered"]], ["M23"])

    def test_an_alternative_makes_an_open_kontrollblick_state_stale(self):
        self.mark("M23", belege=[1])
        state = read_list_state(self.list_path)
        self.add()
        result = ingest.enter_list(self.root, self.list_path, expected_state=state,
                                   doors=base.FakeDoor)
        self.assertEqual(result["state"], "changed")
        self.assertEqual(self.written(), [])

    def test_the_list_keys_check_the_shape_of_alternative_of(self):
        bad = {"label": "X", "alternative_of": {"label": "M23"}}
        self.assertTrue(lists.check_list_fields(bad, 1))


if __name__ == "__main__":
    unittest.main()
