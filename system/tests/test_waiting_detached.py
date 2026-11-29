"""Owner detaches an alternative from its block ("loslösen", door/lists.py "detached").

An alternative shares its original's Beleg marks, similar marks and note.  A
formulation that is really a new statement needs Belege of its own, so Owner can
take it out of the block: it then carries no marks, keeps a note of its own
(where he pastes the passages that carry it), never enters as it stands, and
waits for a research thread to replace it by a draft of its own.

The small store and fake Belegwerk of test_door_ingest.py; the list of
test_door_lists.py (M23 with two Belege, Z1).  Nothing reaches the network.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import ingest, lists, waiting_alternatives  # noqa: E402
from door.store import StoreError  # noqa: E402
from door.waiting_revision import read_list_state, revise_waiting_list  # noqa: E402
from door.waiting_submission import read_waiting_status  # noqa: E402

import test_door_ingest as base  # noqa: E402
from test_door_lists import draft, note_text  # noqa: E402

ALT = "Wer ein Beet des Vereins zertritt, verärgert die anderen Mitglieder."
PASTED = "»Die erfundene Probe wird zweimal gemessen« – S. 12, und der Satz danach."


class DetachedTest(unittest.TestCase):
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
        result = waiting_alternatives.add_alternative(self.root, "kapitel32", "M23", 1, ALT)
        self.assertEqual(result["state"], "written", result)

    # --- helpers --------------------------------------------------------------------

    def by_label(self) -> dict:
        rows, problems = ingest.read_ingestion_file(self.list_path)
        self.assertEqual(problems, [])
        return {record["label"]: record for _, record in rows}

    def answer(self, label, **answer):
        return lists.append_answer(
            lists.answers_path(self.list_path), {"label": label, **answer}, self.by_label()
        )

    def detach(self, label="M23-alt1", **extra):
        given = {"enter": False, "belege": [], "similar": [], "note": None, "detached": True}
        given.update(extra)
        return self.answer(label, **given)

    def status(self) -> dict:
        result = read_waiting_status(self.root, self.list_path.name)
        self.assertTrue(result["ok"], result)
        return result

    def enter(self) -> dict:
        state = read_list_state(self.list_path)
        return ingest.enter_list(self.root, self.list_path, expected_state=state,
                                 doors=base.FakeDoor)

    # --- the answer -----------------------------------------------------------------

    def test_a_detached_alternative_leaves_the_block_with_a_note_of_its_own(self):
        self.answer("M23", enter=True, belege=[1, 2], similar=["S-2"], note="Blocknotiz.")
        self.detach(note=PASTED)
        drafts = {d["label"]: d for d in self.status()["drafts"]}
        alt = drafts["M23-alt1"]
        self.assertTrue(alt["detached"])
        self.assertIsNone(alt["marks_from"], "its marks are no longer the block's")
        self.assertEqual((alt["answer"]["belege"], alt["answer"]["similar"], alt["answer"]["note"]),
                         ([], [], PASTED))
        self.assertFalse(drafts["M23"]["detached"])
        self.assertEqual(drafts["M23"]["answer"]["note"], "Blocknotiz.")
        self.assertEqual(self.status()["counts"]["detached"], 1)

    def test_the_answers_file_keeps_detached_and_a_later_answer_counts(self):
        written = self.detach(note=PASTED)
        self.assertIs(written["detached"], True)
        answers, problems = lists.read_answers(lists.answers_path(self.list_path), self.by_label())
        self.assertEqual(problems, [])
        self.assertEqual(lists.detached_labels(answers), {"M23-alt1"})
        # An answer without the key leaves the block again: the latest line counts.
        self.answer("M23-alt1", enter=False)
        answers, _ = lists.read_answers(lists.answers_path(self.list_path), self.by_label())
        self.assertEqual(lists.detached_labels(answers), set())

    def test_only_an_alternative_can_be_detached(self):
        with self.assertRaises(StoreError) as caught:
            self.detach("M23")
        self.assertIn("only an alternative", str(caught.exception))

    def test_a_detached_alternative_takes_no_mark_to_enter_and_no_marks(self):
        with self.assertRaises(StoreError) as caught:
            self.detach(enter=True)
        self.assertIn("not marked to enter", str(caught.exception))
        with self.assertRaises(StoreError) as caught:
            self.detach(belege=[1])
        self.assertIn("no Beleg or similar marks", str(caught.exception))
        with self.assertRaises(StoreError):
            self.detach(detached="ja")
        self.assertFalse(lists.answers_path(self.list_path).exists())

    # --- entry ----------------------------------------------------------------------

    def test_entry_takes_the_original_and_names_the_detached_one(self):
        self.answer("M23", enter=True, belege=[1])
        self.detach(note=PASTED)
        say_so = ingest.say_so_for(self.root, self.list_path)
        self.assertEqual(say_so["summary"]["to_enter"], ["M23"])
        self.assertEqual(say_so["summary"]["detached"], ["M23-alt1"])
        self.assertNotIn("M23-alt1", say_so["summary"]["marked_not_to_enter"])
        self.assertIn("detached", "\n".join(ingest.render_say_so(say_so["summary"])))
        result = self.enter()
        self.assertEqual(result["state"], "entered", result)
        self.assertEqual([e["label"] for e in result["entered"]], ["M23"])

    def test_a_detached_alternative_never_enters_even_from_a_hand_written_line(self):
        # The guard refuses such a line, so it is read as no answer at all.
        path = lists.answers_path(self.list_path)
        path.write_text(
            '{"label": "M23-alt1", "enter": true, "belege": [], "similar": [], '
            '"note": null, "detached": true, "at": "2026-10-01T08:00:00Z"}\n',
            encoding="utf-8",
        )
        answers, problems = lists.read_answers(path, self.by_label())
        self.assertEqual(answers, {})
        self.assertTrue(problems)

    # --- the thread's part: replace it by a draft of its own --------------------------

    def test_a_thread_replaces_it_by_a_draft_of_its_own_with_its_own_belege(self):
        self.detach(note=PASTED)
        own = draft("M23-eigen", ALT, belege=1, similar=(), proposed="mz",
                    assessment="Aus der losgelösten Alternative M23-alt1; Beleg aus Owners Notiz.")
        result = revise_waiting_list(
            self.root,
            {"name": "kapitel32", "expected_state": read_list_state(self.list_path),
             "replace": [{"label": "M23-alt1", "record": own}]},
            write=True, door=base.FakeDoor(),
        )
        self.assertTrue(result["ok"], result)
        drafts = {d["label"]: d for d in self.status()["drafts"]}
        self.assertEqual(drafts["M23-alt1"]["state"], "replaced")
        self.assertFalse(drafts["M23-alt1"]["detached"])
        self.assertEqual(drafts["M23-eigen"]["state"], "unreviewed")
        self.assertIsNone(drafts["M23-eigen"]["alternative_of"])
        self.assertIsNone(drafts["M23-eigen"]["marks_from"])


if __name__ == "__main__":
    unittest.main()
