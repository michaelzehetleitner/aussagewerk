"""The Werkbank's "loslösen" under an alternative: the button, the page, the Kontrollblick.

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

import test_werkbank_alternative as alternative  # noqa: E402

PASTED = "»Die erfundene Probe wird zweimal gemessen« – S. 12"


class DetachTest(alternative.AlternativeRouteTest):
    """The alternative test's server and helpers; its own tests are not repeated."""

    def detach(self, label="M23-alt1", **changes):
        body = {"label": label, "enter": False, "belege": [], "similar": [], "note": None,
                "wording": 1, "detached": True}
        body.update(changes)
        status, text = self.post("/api/antwort/kapitel32.md", body)
        return status, json.loads(text)

    def detached_article(self, page: str, label: str = "M23-alt1") -> str:
        start = f'<article class="is-detached" data-open data-detached id="{label}">'
        self.assertIn(start, page)
        return page.split(start, 1)[1].split("</article>", 1)[0]

    def test_an_alternative_carries_loslösen_and_the_original_does_not(self):
        self.alternative()
        _, page = self.request("/liste/kapitel32.md")
        block = self.block(page)
        original = block.split('data-label="M23"', 1)[1].split('class="formulation"', 1)[0]
        self.assertNotIn('class="detach"', original)
        self.assertEqual(block.count('class="detach"'), 1, "the alternative's box only")
        self.assertIn("loslösen</button>", block)
        self.assertIn("„loslösen“", page, "the page says what it is for")

    def test_a_detached_alternative_stands_by_itself_with_its_own_note(self):
        self.alternative()
        self.answer({"label": "M23", "enter": True, "belege": [1, 2], "similar": ["S-1"],
                     "note": "Blocknotiz.", "wording": 1})
        status, written = self.detach(note=PASTED)
        self.assertEqual(status, 200, written)
        self.assertIs(written["detached"], True)
        _, page = self.request("/liste/kapitel32.md")
        block = self.block(page)
        self.assertEqual(block.count('class="formulation"'), 1, "the block keeps its original only")
        self.assertIn("Blocknotiz.", block)
        alone = self.detached_article(page)
        self.assertIn('<span class="status">losgelöst</span>', alone)
        self.assertNotIn('data-mark="enter"', alone, "no vormerken")
        self.assertNotIn('class="detach"', alone)
        self.assertNotIn('class="add-formulation"', alone, "no further formulation from here")
        self.assertIn('class="save-fassungen"', alone, "its sentence can still change")
        self.assertIn(f">{PASTED}</textarea>", alone, "its own note")
        self.assertNotIn("Blocknotiz.", alone)
        self.assertIn("Belege des Vorschlags M23 (2), nur zum Lesen", alone)
        self.assertNotIn('data-mark="beleg"', alone.replace(" disabled", "").split("nur zum Lesen")[0])
        self.assertIn('<a href="#M23-alt1" class="">M23-alt1 (losgelöst)</a>', page)

    def test_the_kontrollblick_does_not_show_a_detached_alternative(self):
        self.alternative()
        self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 1})
        self.detach(note=PASTED)
        _, page = self.request("/kontrolle/kapitel32.md?belege=alle")
        self.assertNotIn("M23-alt1", page)
        self.assertEqual(self.review_data()["auswahl"], [{"label": "M23", "wording": 1}])

    def test_the_route_refuses_a_detached_original_or_marks_on_a_detached_one(self):
        self.alternative()
        for label, changes in (("M23", {}), ("M23-alt1", {"enter": True}),
                               ("M23-alt1", {"belege": [1]})):
            status, _ = self.detach(label, **changes)
            self.assertEqual(status, 400, (label, changes))


# The inherited tests run in their own modules; here only the detach ones.
for name in [n for n in dir(alternative.AlternativeRouteTest) if n.startswith("test_")]:
    if name in DetachTest.__dict__:
        continue
    setattr(DetachTest, name, None)

if __name__ == "__main__":
    unittest.main()
