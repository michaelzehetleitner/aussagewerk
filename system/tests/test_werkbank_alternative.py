"""The Werkbank's "+" for an alternative: route, list page, Kontrollblick, Eintragen of both.

A real server over the small store of test_door_ingest.py with the fake
Belegwerk; nothing reaches the network.  The list is kapitel32.md, M23 and Z1.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import lists, waiting_wordings  # noqa: E402

import test_werkbank_fassung as fassung  # noqa: E402

ALT = "Wer ein Beet des Vereins zertritt, verärgert andere."


class AlternativeRouteTest(fassung.FassungTest):
    """The Fassung test's server and helpers, with the alternative's route."""

    def alternative(self, **changes):
        body = {"of": "M23", "based_on": 1, "text": ALT, "text_lang": "de"}
        body.update(changes)
        status, text = self.post("/api/alternative/kapitel32.md", body)
        return status, json.loads(text)

    def block(self, page: str, label: str = "M23") -> str:
        return page.split(f'<article data-open id="{label}">', 1)[1].split("</article>", 1)[0]

    def test_an_alternative_is_a_second_box_in_its_original_s_block(self):
        _, page = self.request("/liste/kapitel32.md")
        block = self.block(page)
        self.assertIn('class="add-formulation"', block)
        self.assertEqual(block.count('class="save-fassungen" disabled>Fassungen speichern'), 1)
        status, result = self.alternative()
        self.assertEqual(status, 200, result)
        self.assertEqual(result["label"], "M23-alt1")
        _, page = self.request("/liste/kapitel32.md")
        self.assertNotIn('<article data-open id="M23-alt1">', page, "no block of its own")
        block = self.block(page)
        self.assertEqual(block.count('class="formulation"'), 2)
        self.assertLess(block.index('data-label="M23"'), block.index('data-label="M23-alt1"'))
        self.assertIn('id="M23-alt1" data-label="M23-alt1"', block)
        self.assertIn(f">{ALT}</textarea>", block)
        self.assertIn("Alternative, von dir an der Werkbank", block)
        self.assertEqual(block.count('data-mark="enter"'), 2, "each formulation its own vormerken")
        self.assertEqual(block.count("Belege dieses Vorschlags (2)"), 1, "one set of Belege")
        self.assertEqual(block.count('data-mark="beleg"'), 2, "the block's two Belege, once")
        self.assertEqual(block.count('data-mark="similar"'), 2, "the similar statements, once")
        self.assertEqual(block.count('class="note"'), 1)
        self.assertEqual(block.count('class="save-fassungen"'), 1)
        self.assertIn('<a href="#M23" class="">M23 +1</a>', page)

    def test_the_sentence_boxes_stand_in_their_own_column_beside_the_belege(self):
        self.alternative()
        _, page = self.request("/liste/kapitel32.md")
        block = self.block(page)
        side = block.split('<aside class="sentences"', 1)[1].split("</aside>", 1)[0]
        reading = block.split('<div class="reading">', 1)[1]
        self.assertEqual(side.count('class="formulation"'), 2, "every formulation in the side box")
        for part in ('data-mark="enter"', 'class="add-formulation"', 'class="save-fassungen"',
                     'class="fassungen"'):
            self.assertIn(part, side)
        for part in ('data-mark="beleg"', "Belege dieses Vorschlags", 'class="note"', 'data-mark="similar"'):
            self.assertNotIn(part, side)
            self.assertIn(part, reading)
        self.assertLess(block.index("<aside"), block.index('<div class="reading">'),
                        "narrow, the boxes stand above the Belege")
        self.assertIn('<details class="beleg" id="M23-beleg-1" open>', block)
        self.assertIn('<body class="list-page" data-list="kapitel32.md" data-owner="mz">', page)
        wide = page.split("@media (min-width: 1100px) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("position: sticky; top: 1rem;", wide)
        self.assertIn("grid-template-columns: minmax(0, 46rem) minmax(20rem, 26rem)", wide)
        self.assertNotIn("scroll-margin", page)
        self.assertNotIn("data-pinned", page)
        plus = side.index('<div class="plus-row"><button type="button" class="add-formulation"')
        self.assertLess(side.rindex('class="formulation"'), plus, "the + stands under the last box")
        self.assertLess(plus, side.index('class="save-fassungen"'), "and Fassungen speichern below it")
        self.assertIn(".plus-row { text-align: center;", page)
        self.assertIn("resize: none; overflow: hidden;", page, "sentence boxes grow, never scroll")
        self.assertIn('<span class="status f-count">2 Formulierungen</span>', block)

    def test_the_kontrollblick_heading_is_plain_again(self):
        self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 1})
        _, page = self.request("/kontrolle/kapitel32.md?belege=alle")
        self.assertIn('<article class="review-item" id="M23">\n<h2 class="verbatim">', page)
        self.assertNotIn("review-pinned", page)

    def test_an_alternative_made_the_old_way_takes_the_block_s_marks(self):
        self.alternative()
        # The old page answered the alternative with marks of its own:
        self.answer({"label": "M23-alt1", "enter": True, "belege": [2], "wording": 1})
        self.answer({"label": "M23", "enter": False, "belege": [1], "similar": ["S-2"], "wording": 1})
        _, page = self.request("/liste/kapitel32.md")
        block = self.block(page)
        self.assertIn('data-n="1" title="als Beleg mitnehmen" checked', block)
        self.assertNotIn('data-n="2" title="als Beleg mitnehmen" checked', block)
        alt_box = block.split('data-label="M23-alt1"', 1)[1]
        self.assertIn('data-mark="enter" checked', alt_box)

    def test_the_block_s_answers_go_in_one_request_with_one_set_of_marks(self):
        self.alternative()
        answers = [
            {"label": "M23", "enter": False, "belege": [2], "similar": ["S-1"], "note": "N", "wording": 1},
            {"label": "M23-alt1", "enter": True, "belege": [2], "similar": ["S-1"], "note": "N", "wording": 1},
        ]
        status, text = self.post("/api/antwort/kapitel32.md", answers)
        self.assertEqual(status, 200, text)
        self.assertEqual([a["label"] for a in json.loads(text)], ["M23", "M23-alt1"])
        broken = [dict(answers[0]), dict(answers[1], wording=7)]
        status, _ = self.post("/api/antwort/kapitel32.md", broken)
        self.assertEqual(status, 400)
        path = lists.answers_path(self.list_path)
        self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 2,
                         "a refused block writes no line")

    def test_a_stale_plus_is_refused_with_the_newer_fassung(self):
        self.reword()  # Fassung 2 of M23, from another tab
        status, result = self.alternative(based_on=1)
        self.assertEqual(status, 409)
        self.assertEqual((result["state"], result["current"]["wording"]), ("conflict", 2))
        self.assertEqual(self.request("/liste/kapitel32.md")[1].count('id="M23-alt1"'), 0)

    def test_the_route_takes_only_the_page_s_own_requests_and_mz_s_hand(self):
        status, _ = self.request("/api/alternative/kapitel32.md",
                                 {"of": "M23", "based_on": 1, "text": ALT},
                                 {"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        status, _ = self.post("/api/alternative/kapitel32.md",
                              {"of": "M23", "based_on": 1, "text": ALT, "by": "agent"})
        self.assertEqual(status, 400)
        status, _ = self.post("/api/alternative/kapitel32.md",
                              {"of": "M23", "based_on": 1, "text": ALT}, Origin="http://evil.example")
        self.assertEqual(status, 403)

    def test_both_marked_are_named_on_the_kontrollblick_and_enter_as_two_statements(self):
        self.alternative()
        self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 1})
        self.answer({"label": "M23-alt1", "enter": True, "belege": [2], "wording": 1})
        _, page = self.request("/kontrolle/kapitel32.md?belege=alle")
        self.assertIn("M23-alt1 · Alternative zu M23", page)
        self.assertIn("M23 und M23-alt1 werden als zwei Aussagen eingetragen, alle mit den "
                      "Belegen des Vorschlags.", page)
        self.assertNotIn("stelle=30200:30300", page, "the alternative's own old mark is not shown")
        data = self.review_data()
        self.assertEqual(data["auswahl"], [{"label": "M23", "wording": 1},
                                           {"label": "M23-alt1", "wording": 1}])
        status, result = self.eintragen(data)
        self.assertEqual(status, 200, result)
        self.assertEqual([i["label"] for i in result["eingetragen"]], ["M23", "M23-alt1"])
        first, second = self.written()
        self.assertEqual(second["text"], ALT)
        self.assertEqual([b["text_start"] for b in second["belege"]],
                         [b["text_start"] for b in first["belege"]])
        self.assertIn("alternative to draft M23", second["origin"])
        self.assertNotEqual(first["id"], second["id"])

    def test_the_alternative_s_sentence_changes_on_its_own(self):
        self.alternative()
        status, text = self.post("/api/fassung/kapitel32.md",
                                 {"label": "M23-alt1", "based_on": 1, "text": ALT + " Neu."})
        self.assertEqual(status, 200, text)
        lines = self.wordings()
        self.assertEqual([(line["label"], line["wording"]) for line in lines], [("M23-alt1", 2)])
        self.assertEqual(
            waiting_wordings.read_wordings(waiting_wordings.wordings_path(self.list_path),
                                           {"M23", "M23-alt1", "Z1"})[0].get("M23"), None
        )


# The inherited tests run in their own module; here only the alternative's.
for name in [n for n in dir(fassung.FassungTest) if n.startswith("test_")]:
    if name in AlternativeRouteTest.__dict__:
        continue
    setattr(AlternativeRouteTest, name, None)


if __name__ == "__main__":
    unittest.main()
