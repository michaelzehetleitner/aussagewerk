"""The Werkbank's Fassungen and its Eintragen (werkbank/server.py, pages.py, list_entry.py).

A real server on a free port of 127.0.0.1 over the small store of
test_door_ingest.py, with the fake Belegwerk door: nothing here reaches the
network.  The list is kapitel32.md with the drafts M23 and Z1.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from html import unescape
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import belege_view, lists, waiting_wordings  # noqa: E402
from door.waiting_revision import read_list_state  # noqa: E402
from werkbank import server as werkbank_server  # noqa: E402

import test_door_ingest as base  # noqa: E402
from test_door_lists import draft, note_text  # noqa: E402
from test_werkbank_server import VIEWER, free_port  # noqa: E402

HEADERS = {"Content-Type": "application/json", "X-Werkbank": "1"}
NEW = "Vereinsmitglieder ärgern sich, sobald ein Beet des Vereins zertreten wird."


class FassungTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        (self.root / "waiting").mkdir()
        self.drafts = [
            draft("M23", "Vereinsmitglieder ärgern sich."),
            draft("Z1", "Es gibt Unwetter.", belege=1),
        ]
        self.list_path = self.root / "waiting" / "kapitel32.md"
        self.list_path.write_text(note_text(self.drafts), encoding="utf-8")

        original = belege_view.attach_contexts
        self.addCleanup(setattr, belege_view, "attach_contexts", original)
        belege_view.attach_contexts = lambda nodes, sentences, **_: [
            beleg.__setitem__("context", {"checked": True, "problem": "im Test nicht abgerufen"})
            for node in nodes for beleg in node["belege"]
        ]

        self.port = free_port()
        self.bench = werkbank_server.Werkbank(
            self.root, VIEWER, Path("aussagewerk.py"), self.root, belegwerk=base.FakeDoor
        )
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", self.port), werkbank_server.make_handler(self.bench, self.port)
        )
        self.server.RequestHandlerClass.log_message = lambda *args: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    # --- helpers ------------------------------------------------------------------

    def request(self, path: str, body=None, headers: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers or {}
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read().decode("utf-8")

    def post(self, path: str, body, **headers):
        return self.request(path, body, {**HEADERS, **headers})

    def reword(self, **changes):
        body = {"label": "M23", "based_on": 1, "text": NEW, "text_lang": "de"}
        body.update(changes)
        status, text = self.post("/api/fassung/kapitel32.md", body)
        return status, json.loads(text)

    def agent_reword(self, based_on=1, text=NEW + " (Agent)"):
        result = waiting_wordings.reword_draft(self.root, {
            "name": "kapitel32", "label": "M23", "based_on": based_on, "text": text,
            "by": "agent", "where": "thread", "where_detail": "Thread Gartenbau",
        }, write=True)
        self.assertEqual(result["state"], "written", result)

    def answer(self, body):
        return self.post("/api/antwort/kapitel32.md", body)

    def wordings(self) -> list:
        path = waiting_wordings.wordings_path(self.list_path)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def written(self) -> list:
        return [
            json.loads(line)
            for path in sorted((self.root / "inbox").glob("ingest_*.jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def review_data(self) -> dict:
        status, page = self.request("/kontrolle/kapitel32.md?belege=alle")
        self.assertEqual(status, 200, page)
        box = re.search(r'<div class="eintragen" data-list="([^"]*)" data-stand="([^"]*)" '
                        r'data-auswahl="([^"]*)">', page)
        self.assertIsNotNone(box, page)
        return {
            "stand": json.loads(unescape(box.group(2))),
            "auswahl": json.loads(unescape(box.group(3))),
        }

    def eintragen(self, data: dict, sitzung="sitzung-test-0001", **headers):
        status, text = self.post(
            "/api/eintragen/kapitel32.md", {**data, "sitzung": sitzung}, **headers
        )
        return status, json.loads(text)

    # --- the list page ------------------------------------------------------------

    def test_the_sentence_stands_editable_with_its_fassung_and_an_explicit_save(self):
        status, page = self.request("/liste/kapitel32.md")
        self.assertEqual(status, 200, page)
        self.assertIn('data-wording="1"', page)
        self.assertIn('class="statement sentence-edit"', page)
        self.assertIn(">Vereinsmitglieder ärgern sich.</textarea>", page)
        self.assertIn('class="save-fassungen" disabled>Fassungen speichern', page)
        self.assertIn("Fassung 1 · vom Agenten · aus der Liste", page)

    def test_a_saved_fassung_is_the_current_sentence_and_the_first_is_folded(self):
        status, result = self.reword()
        self.assertEqual(status, 200, result)
        self.assertEqual(result["state"], "written")
        self.assertEqual(result["previous"]["wording"], 1)
        [line] = self.wordings()
        self.assertEqual((line["by"], line["where"], line["text"]), ("mz", "werkbank", NEW))
        _, page = self.request("/liste/kapitel32.md")
        self.assertIn('data-wording="2"', page)
        self.assertIn(f">{NEW}</textarea>", page)
        self.assertIn("Frühere Fassungen (1)", page)
        self.assertIn("Vereinsmitglieder ärgern sich.</span>", page)
        self.assertIn("Fassung 2 · von dir · an der Werkbank", page)

    def test_a_save_on_an_outdated_fassung_is_refused_with_the_newer_one(self):
        self.assertEqual(self.reword()[0], 200)
        status, result = self.reword(text="Eine zweite Fassung aus einem anderen Tab.")
        self.assertEqual(status, 409)
        self.assertEqual(result["state"], "conflict")
        self.assertEqual((result["current"]["wording"], result["current"]["text"]), (2, NEW))
        self.assertEqual(len(self.wordings()), 1)
        status, result = self.reword(based_on=2, text="Eine zweite Fassung aus einem anderen Tab.")
        self.assertEqual((status, result["state"]), (200, "written"))

    def test_the_fassung_route_takes_only_the_page_s_own_requests(self):
        status, _ = self.request("/api/fassung/kapitel32.md", {"label": "M23"},
                                 {"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        status, _ = self.post("/api/fassung/kapitel32.md", {"label": "M23", "based_on": 1,
                                                            "text": NEW},
                              Origin="http://evil.example")
        self.assertEqual(status, 403)
        status, _ = self.post("/api/fassung/kapitel32.md", {"label": "M23", "based_on": 1,
                                                            "text": NEW, "by": "agent"})
        self.assertEqual(status, 400, "the page cannot write in anyone's name but Owner's")
        status, _ = self.post("/api/fassung/..%2Fstatements.jsonl",
                              {"label": "M23", "based_on": 1, "text": NEW})
        self.assertEqual(status, 400)
        self.assertEqual(self.wordings(), [])

    def test_an_answer_names_the_fassung_shown_and_no_fassung_that_does_not_exist(self):
        status, text = self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 1})
        self.assertEqual(status, 200, text)
        self.assertEqual(json.loads(text)["wording"], 1)
        status, _ = self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 2})
        self.assertEqual(status, 400)

    def test_an_agent_fassung_after_mz_s_mark_shows_the_mark_lapsed(self):
        self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 1})
        self.agent_reword()
        _, page = self.request("/liste/kapitel32.md")
        article = page.split('id="M23"', 1)[1].split("</article>", 1)[0]
        self.assertIn("Vormerkung erloschen", article)
        self.assertNotIn('data-mark="enter" checked', article)
        self.assertIn("vom Agenten · im Thread (Thread Gartenbau)", article)
        self.assertIn('<a href="#M23" class="">', page, "a lapsed mark shows no dot in the list's navigation")

    def test_the_overview_counts_no_fassungen_file_as_another_file(self):
        self.reword()
        _, page = self.request("/")
        self.assertNotIn("andere Dateien", page)

    def test_the_command_line_way_names_the_page_s_state(self):
        _, page = self.request("/liste/kapitel32.md")
        state = json.dumps(read_list_state(self.list_path), sort_keys=True)
        self.assertIn("--expected-state", page)
        self.assertIn(state.replace('"', "&quot;"), page)

    # --- the Kontrollblick and its button --------------------------------------------

    def test_the_button_stands_only_with_the_whole_selection(self):
        self.answer({"label": "Z1", "enter": True, "belege": [1], "wording": 1})
        _, filtered = self.request("/kontrolle/kapitel32.md")
        self.assertNotIn('id="eintragen"', filtered)
        self.assertNotIn("<script", filtered)
        self.assertIn("?belege=alle", filtered)
        data = self.review_data()
        self.assertEqual(data["stand"], read_list_state(self.list_path))
        self.assertEqual(data["auswahl"], [{"label": "Z1", "wording": 1}])

    def test_a_lapsed_mark_is_named_on_the_kontrollblick_and_does_not_enter(self):
        self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 1})
        self.agent_reword()
        _, page = self.request("/kontrolle/kapitel32.md?belege=alle")
        self.assertIn("Vormerkung erloschen", page)
        self.assertIn("M23", page)
        self.assertNotIn('id="eintragen"', page)

    def test_eintragen_enters_what_the_page_showed_once(self):
        self.reword()
        self.answer({"label": "M23", "enter": True, "belege": [1], "similar": ["S-2"],
                     "wording": 2})
        data = self.review_data()
        self.assertEqual(data["auswahl"], [{"label": "M23", "wording": 2}])
        status, result = self.eintragen(data)
        self.assertEqual(status, 200, result)
        self.assertFalse(result["wiederholt"])
        [item] = result["eingetragen"]
        self.assertEqual((item["label"], item["wording"]), ("M23", 2))
        self.assertEqual(item["statement"]["text"], NEW)
        self.assertEqual(item["statement"]["status"], "attested")
        [record] = self.written()
        self.assertEqual(record["id"], item["id"])
        self.assertIn("draft M23, Fassung 2", record["origin"])
        self.assertEqual(result["offen"], 1)

        again_status, again = self.eintragen(data)
        self.assertEqual(again_status, 200)
        self.assertTrue(again["wiederholt"])
        self.assertEqual(again["eingetragen"][0]["id"], item["id"])
        self.assertEqual(len(self.written()), 1, "a second click enters nothing again")

    def test_eintragen_after_a_change_is_refused_and_says_what_changed(self):
        self.answer({"label": "M23", "enter": True, "belege": [1], "wording": 1})
        data = self.review_data()
        waiting_wordings.reword_draft(self.root, {
            "name": "kapitel32", "label": "M23", "based_on": 1, "text": NEW,
            "by": "mz", "where": "viewer",
        }, write=True)
        before = base.snapshot(self.root)
        status, result = self.eintragen(data)
        self.assertEqual(status, 409, result)
        self.assertIn("nichts eingetragen", result["error"])
        self.assertIn("Neue Fassungen in der Liste: 0 → 1", result["problems"])
        self.assertIn("Neue Fassung bei M23", result["problems"])
        self.assertEqual(base.snapshot(self.root), before)

    def test_eintragen_takes_only_the_page_s_own_well_formed_requests(self):
        self.answer({"label": "Z1", "enter": True, "belege": [1], "wording": 1})
        data = self.review_data()
        status, _ = self.request("/api/eintragen/kapitel32.md", {**data, "sitzung": "s-12345678"},
                                 {"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        for broken in (
            {"stand": data["stand"], "auswahl": data["auswahl"]},
            {**data, "stand": {"revision": 0}, "sitzung": "s-12345678"},
            {**data, "auswahl": [], "sitzung": "s-12345678"},
            {**data, "sitzung": "kurz"},
        ):
            status, _ = self.post("/api/eintragen/kapitel32.md", broken)
            self.assertEqual(status, 400, broken)
        self.assertEqual(self.written(), [])

    def test_eintragen_of_the_last_drafts_moves_the_list_with_its_fassungen(self):
        self.reword()
        for label, wording in (("M23", 2), ("Z1", 1)):
            self.answer({"label": label, "enter": True, "belege": [1], "wording": wording})
        status, result = self.eintragen(self.review_data())
        self.assertEqual(status, 200, result)
        self.assertEqual(result["liste_verschoben"], "harvested/kapitel32.md")
        self.assertTrue((self.root / "harvested" / "kapitel32.wordings.jsonl").exists())
        again_status, again = self.eintragen({"stand": {}, "auswahl": []})
        self.assertEqual(again_status, 400, "a new page session needs a readable request")
        status, again = self.eintragen(
            {"stand": read_list_state(self.root / "harvested" / "kapitel32.md"),
             "auswahl": [{"label": "M23", "wording": 2}]},
        )
        self.assertEqual((status, again["wiederholt"]), (200, True),
                         "the first result stays readable after the list moved")


if __name__ == "__main__":
    unittest.main()
