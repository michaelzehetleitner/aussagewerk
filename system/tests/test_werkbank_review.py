"""Final review uses the entry selection without changing its evidence or marks."""

from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from html import escape
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

import test_door_ingest as base
from test_door_lists import draft, note_text
from werkbank import pages, review
from werkbank.server import Werkbank


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        (self.root / "waiting").mkdir()
        self.path = self.root / "waiting" / "review.md"
        self.records = [draft("chosen", "A  statement\nwith <exact> wording."), draft("other", "Other draft.")]
        self.records[0]["assessment"] = "AGENT_ASSESSMENT"
        self.records[0]["similar"][0]["note"] = "LIST_EXPLANATION"
        self.records[0]["belege"][1]["quote"] = "A  quotation\nwith <exact> wording."
        self.path.write_text(note_text(self.records))
        self.bench = Werkbank(self.root, "http://127.0.0.1:8791", Path("door.py"), self.root)
        self.bench.append_answer(self.path.name, {
            "label": "chosen", "enter": True, "belege": [2],
            "similar": ["S-1", "S-2"], "note": "RESEARCH_NOTE",
        })

    def read_review(self, **kwargs):
        def verify(nodes, sentences, **_):
            self.assertEqual(sentences, 0)
            for node in nodes:
                for beleg in node["belege"]:
                    beleg["context"] = {"checked": True, "pre": "SOURCE_CONTEXT_BEFORE", "post": "SOURCE_CONTEXT_AFTER"}

        with patch("door.belege_view.attach_contexts", side_effect=verify):
            return self.bench.review_view(self.path.name, **kwargs)

    def test_review_matches_selected_entry_and_preserves_all_store_files(self):
        before = base.snapshot(self.root)
        view = self.read_review()
        [entry] = view["entries"]
        self.assertEqual(entry["text"], self.records[0]["text"])
        self.assertEqual([b["text_start"] for b in entry["belege"]], [30200])
        self.assertEqual([s["id"] for s in entry["statements"]], ["S-1"])
        self.assertEqual([s["id"] for s in entry["excluded"]], ["S-2"])
        self.assertEqual(base.snapshot(self.root), before)

    def test_exact_words_without_context_notes_or_agent_explanations(self):
        html = pages.render_review(self.read_review())
        self.assertIn(escape(self.records[0]["text"]), html)
        self.assertIn(escape(self.records[0]["belege"][1]["quote"]), html)
        self.assertIn(base.STATEMENTS[0]["text"], html)
        for absent in (base.STATEMENTS[1]["text"], "Other draft.", "AGENT_ASSESSMENT", "LIST_EXPLANATION", "RESEARCH_NOTE", "SOURCE_CONTEXT_BEFORE", "SOURCE_CONTEXT_AFTER", '<input', '<textarea', '<script'):
            self.assertNotIn(absent, html)
        self.assertIn("bleiben aber für die Übernahme ausgewählt", html)

    def test_all_selected_mode_retains_the_proposed_status(self):
        view = self.read_review(attested_only=False)
        [entry] = view["entries"]
        self.assertEqual([s["status"] for s in entry["statements"]], ["attested", "proposed"])
        self.assertEqual(entry["excluded"], [])
        self.assertIn(base.STATEMENTS[1]["text"], pages.render_review(view))

    def test_entered_replaced_and_closed_drafts_are_not_offered_again(self):
        original = self.bench.read_list(self.path.name)
        for mode in ("entered", "replaced", "closed"):
            view = copy.deepcopy(original)
            if mode == "entered":
                view["entered"]["chosen"] = "S-99"
            else:
                view["changes"][mode]["chosen"] = "replacement-or-reason"
            self.assertEqual(review.select_review_rows(view), [])

    def test_broken_answers_do_not_produce_a_plausible_partial_review(self):
        view = self.bench.read_list(self.path.name)
        view["problems"].append("missing archived answers")
        with self.assertRaises(base.StoreError):
            review.select_review_rows(view)

    def test_empty_selection_stays_empty(self):
        self.bench.append_answer(self.path.name, {
            "label": "chosen", "enter": False, "belege": [2], "similar": ["S-1"], "note": None,
        })
        with patch("door.belege_view.attach_contexts") as fetch:
            view = self.bench.review_view(self.path.name)
        self.assertEqual(view["entries"], [])
        fetch.assert_not_called()

    def test_list_explanation_is_labeled_separately_from_the_statement(self):
        with patch("door.belege_view.attach_contexts"):
            html = pages.render_list(self.bench.list_view(self.path.name))
        self.assertIn('class="choice-note">Hinweis aus der Vorschlagsliste: LIST_EXPLANATION', html)


if __name__ == "__main__":
    unittest.main()
