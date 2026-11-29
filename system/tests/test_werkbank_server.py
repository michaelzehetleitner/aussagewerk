"""Tests for the Werkbank service (system/werkbank/): its pages and its one write.

A real server on a free port of 127.0.0.1 over the small store of
test_door_ingest.py with one list in its waiting room.  The Belegwerk is not
asked: the contexts are stubbed, so nothing here depends on it running.
"""

from __future__ import annotations

import json
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import belege_view, lists  # noqa: E402
from werkbank import server as werkbank_server  # noqa: E402

import test_door_ingest as base  # noqa: E402
from test_door_lists import draft, note_text  # noqa: E402

VIEWER = "http://127.0.0.1:8791"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class WerkbankTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        (self.root / "waiting").mkdir()
        self.drafts = [
            draft("M23", "Vereinsmitglieder ärgern sich."),
            draft("Z1", "Es gibt Unwetter.", belege=1),
        ]
        self.list_path = self.root / "waiting" / "kapitel32.md"
        self.list_path.write_text(note_text(self.drafts), encoding="utf-8")
        (self.root / "waiting" / "notiz-ohne-kurznamen.md").write_text(
            note_text([{"text": "Ein Satz.", "belege": [base.beleg()]}]), encoding="utf-8"
        )

        original = belege_view.attach_contexts
        self.addCleanup(setattr, belege_view, "attach_contexts", original)
        belege_view.attach_contexts = lambda nodes, sentences, **_: [
            beleg.__setitem__("context", {"problem": "im Test nicht abgerufen"})
            for node in nodes for beleg in node["belege"]
        ]

        self.port = free_port()
        bench = werkbank_server.Werkbank(self.root, VIEWER, Path("aussagewerk.py"), self.root)
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", self.port), werkbank_server.make_handler(bench, self.port)
        )
        self.server.RequestHandlerClass.log_message = lambda *args: None
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def request(self, path: str, body: dict | None = None, headers: dict | None = None):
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

    def answer(self, body: dict, **headers):
        sent = {"Content-Type": "application/json", "X-Werkbank": "1"}
        sent.update(headers)
        return self.request("/api/antwort/kapitel32.md", body, sent)

    def answers_on_disk(self) -> list:
        path = lists.answers_path(self.list_path)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    # --- pages ----------------------------------------------------------------

    def test_the_overview_shows_the_lists_and_counts_the_rest(self):
        status, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("/liste/kapitel32.md", page)
        self.assertIn("Außerdem 1 andere Dateien", page)

    def test_a_list_page_shows_every_draft_with_its_marks_and_the_viewer_link(self):
        status, page = self.request("/liste/kapitel32.md")
        self.assertEqual(status, 200, page)
        self.assertIn('id="M23"', page)
        self.assertIn('data-mark="enter"', page)
        self.assertIn(f"{VIEWER}/viewer/{base.DOC}#stelle=30000:30100", page)
        self.assertIn("--answers --by mz", page)

    def test_a_list_page_shows_the_marks_the_answers_file_holds(self):
        self.answer({"label": "Z1", "enter": True, "belege": [1]})
        status, page = self.request("/liste/kapitel32.md")
        self.assertIn('data-mark="enter" checked', page)
        self.assertIn('class="marked"', page)

    def test_review_route_reads_the_selected_words_without_writing(self):
        self.answer({"label": "Z1", "enter": True, "belege": [1], "similar": ["S-2"]})
        before = base.snapshot(self.root)
        status, page = self.request("/kontrolle/kapitel32.md")
        self.assertEqual(status, 200, page)
        self.assertIn("Es gibt Unwetter.", page)
        self.assertNotIn("Vereinsmitglieder ärgern sich.", page)
        self.assertNotIn(base.STATEMENTS[1]["text"], page)
        status, page = self.request("/kontrolle/kapitel32.md?belege=alle")
        self.assertEqual(status, 200, page)
        self.assertIn(base.STATEMENTS[1]["text"], page)
        self.assertEqual(base.snapshot(self.root), before)

    def test_a_note_that_is_no_list_is_not_served_as_one(self):
        status, _ = self.request("/liste/notiz-ohne-kurznamen.md")
        self.assertEqual(status, 404)

    def test_nothing_outside_the_waiting_room_is_served(self):
        status, _ = self.request("/liste/..%2Fstatements.jsonl")
        self.assertEqual(status, 404)

    # --- the one write -------------------------------------------------------

    def test_an_answer_is_appended_to_the_answers_file(self):
        status, body = self.answer({"label": "M23", "enter": True, "belege": [2], "similar": ["S-1"]})
        self.assertEqual(status, 200, body)
        [line] = self.answers_on_disk()
        self.assertEqual((line["label"], line["belege"], line["similar"]), ("M23", [2], ["S-1"]))

    def test_an_answer_without_the_werkbank_header_is_refused(self):
        status, _ = self.request(
            "/api/antwort/kapitel32.md", {"label": "M23", "enter": True},
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(self.answers_on_disk(), [])

    def test_an_answer_from_a_foreign_origin_is_refused(self):
        status, _ = self.answer({"label": "M23", "enter": True}, Origin="https://example.org")
        self.assertEqual(status, 403)
        self.assertEqual(self.answers_on_disk(), [])

    def test_a_request_to_another_host_is_refused(self):
        status, _ = self.request("/", headers={"Host": "example.org"})
        self.assertEqual(status, 421)

    def test_an_answer_the_list_does_not_allow_is_refused(self):
        status, body = self.answer({"label": "Z1", "enter": True, "belege": [3]})
        self.assertEqual(status, 400)
        self.assertIn("Beleg 3", json.loads(body)["error"])

    def test_an_entered_draft_takes_no_more_answers(self):
        text = self.list_path.read_text(encoding="utf-8")
        self.list_path.write_text(
            text + lists.entered_line("2026-09-25T00:00:00Z", [("M23", "S-99")], "a.jsonl", "x") + "\n",
            encoding="utf-8",
        )
        status, body = self.answer({"label": "M23", "enter": False})
        self.assertEqual(status, 400)
        self.assertIn("S-99", body)


if __name__ == "__main__":
    unittest.main()
