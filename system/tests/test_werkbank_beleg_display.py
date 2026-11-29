"""A Beleg's work and printed page from the Belegwerk, and the draft's own Belege set apart.

Owner saw "Werk nicht erfasst · keine gedruckte Seite erfasst" on a Beleg whose
quote cite() had just confirmed: the list record carried neither, and the page
fell back.  Now the page takes both from what the Belegwerk says about the
passage (cite's exact locator, papers()), and says "nicht erfasst" only when
the library does not know either.  A stand-in door; nothing reaches the network.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import belege_view  # noqa: E402
from werkbank import pages  # noqa: E402

DOC = "zot_0000000000000abc"
TEXT = "Davor steht etwas. Rhubarb is displayed at the village market. Danach auch."
QUOTE = "Rhubarb is displayed at the village market."
START = TEXT.index(QUOTE)
END = START + len(QUOTE)


class LibraryDoor:
    """read, cite and papers for one document, counting the calls."""

    trace = "trace-test"

    def __init__(self, pages=("212",), paper=True, verified=True):
        self.pages, self.paper, self.verified = list(pages), paper, verified
        self.calls = []

    def call(self, tool, **args):
        self.calls.append(tool)
        if tool == "read":
            return {"text": TEXT, "selection_start_in_text": START, "selection_end_in_text": END}
        if tool == "cite":
            return {
                "status": "verified" if self.verified else "not_found",
                "locators": [{"text_start": START, "text_end": END, "exact": True,
                              "printed_pages": self.pages}],
            }
        if tool == "papers":
            if not self.paper:
                return {"papers": []}
            return {"papers": [{"doc_id": DOC, "year": 1990, "title": "Status and Honour",
                                "authors": [{"lastName": "Elias"}, {"lastName": "Scotson"}]}]}
        raise AssertionError(tool)


def beleg(**extra) -> dict:
    return {"doc_id": DOC, "text_start": START, "text_end": END, "quote": QUOTE, **extra}


def attach(door, *belege_):
    nodes = [{"belege": list(belege_) or [beleg()]}]
    with patch.object(belege_view, "open_belegwerk", lambda: door):
        belege_view.attach_contexts(nodes, 1)
    return nodes[0]["belege"]


class LibraryKnowsTest(unittest.TestCase):
    def test_work_and_printed_page_come_from_the_belegwerk_when_the_record_has_none(self):
        [shown] = attach(LibraryDoor())
        parts = belege_view.beleg_parts(shown)
        self.assertTrue(shown["context"]["checked"])
        self.assertEqual(parts["pages"], "S. 212")
        self.assertIn("Elias", parts["work"])
        self.assertIn("(1990)", parts["work"])
        self.assertNotIn("nicht erfasst", parts["work"] + parts["pages"])
        self.assertNotIn("work", shown, "the record itself is not changed")
        self.assertNotIn("printed_pages", shown)

    def test_nicht_erfasst_only_when_the_library_does_not_know(self):
        [shown] = attach(LibraryDoor(pages=(), paper=False))
        parts = belege_view.beleg_parts(shown)
        self.assertEqual(parts["work"], "Werk nicht erfasst")
        self.assertEqual(parts["pages"], "keine gedruckte Seite erfasst")

    def test_a_confirmed_quote_with_unknown_folio_does_not_display_none_as_a_page(self):
        [shown] = attach(LibraryDoor(pages=(None,)))
        self.assertTrue(shown["context"]["checked"])
        self.assertEqual(shown["context"]["printed_pages"], [])
        self.assertEqual(belege_view.beleg_parts(shown)["pages"], "keine gedruckte Seite erfasst")

    def test_missing_folios_preserve_real_labels_and_do_not_hide_context_folios(self):
        for labels, expected in (([None, "iv", "v"], "S. iv–v"), ([None, 0], "S. 0")):
            with self.subTest(labels=labels):
                self.assertEqual(belege_view.beleg_parts(beleg(printed_pages=labels))["pages"], expected)
        shown = beleg(printed_pages=[None], context={"printed_pages": ["S174"]})
        self.assertEqual(belege_view.beleg_parts(shown)["pages"], "S. S174")

    def test_an_unconfirmed_quote_lends_no_printed_page(self):
        [shown] = attach(LibraryDoor(verified=False))
        self.assertEqual(belege_view.beleg_parts(shown)["pages"], "keine gedruckte Seite erfasst")

    def test_what_the_record_names_wins_and_papers_is_asked_once_per_document(self):
        door = LibraryDoor(pages=("999",))
        named, bare, second = attach(
            door, beleg(work="Eigenes Werk (2001)", printed_pages=["5"]), beleg(), beleg()
        )
        parts = belege_view.beleg_parts(named)
        self.assertEqual((parts["work"], parts["pages"]), ("Eigenes Werk (2001)", "S. 5"))
        self.assertIn("Elias", belege_view.beleg_parts(second)["work"])
        self.assertEqual(door.calls.count("papers"), 1)

    def test_an_unreachable_belegwerk_says_so_and_invents_nothing(self):
        def refuse():
            raise OSError("connection refused")

        nodes = [{"belege": [beleg()]}]
        with patch.object(belege_view, "open_belegwerk", refuse):
            belege_view.attach_contexts(nodes, 1)
        parts = belege_view.beleg_parts(nodes[0]["belege"][0])
        self.assertEqual(parts["work"], "Werk nicht erfasst")
        self.assertIn("nicht erreichbar", parts["context"]["problem"])


class OwnBelegeApartTest(unittest.TestCase):
    def test_the_draft_s_own_belege_stand_under_their_heading_before_the_similar_statements(self):
        record = {
            "label": "rhubarb-display", "text": "Ein Satz.", "proposed": "agent_text",
            "assessment": "Steht so im Text.",
            "belege": [beleg(context={"checked": True, "work": "Elias & Scotson (1990). Status",
                                      "printed_pages": ["212"]})],
            "similar": [{"id": "S-38", "mark": "near"}],
        }
        statements = {"S-38": {"status": "attested", "text": "Eine andere Aussage."}}
        html = "\n".join(pages.render_draft(record, {"belege": [1]}, None, statements, "http://v"))
        own = html.index("Belege dieses Vorschlags (1)")
        first = html.index("<b>Beleg 1</b>")
        assessment = html.index("Steht so im Text.")
        similar = html.index("Aussagen im Aussagewerk, die als weiterer Beleg mitkommen können")
        self.assertLess(own, first)
        self.assertLess(first, assessment)
        self.assertLess(assessment, similar)
        self.assertIn("Elias &amp; Scotson (1990). Status · S. 212", html)
        for mark in ('data-mark="enter"', 'data-mark="beleg" data-n="1" title="als Beleg mitnehmen" checked',
                     'data-mark="similar" data-id="S-38"'):
            self.assertIn(mark, html)
        self.assertEqual(len(re.findall(r'<section class="own-belege">', html)), 1)


if __name__ == "__main__":
    unittest.main()
