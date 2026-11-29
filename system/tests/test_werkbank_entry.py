"""Tests for /neu: a statement from the Beleg viewer, entered on Owner's click.

A real Werkbank on a free port of 127.0.0.1 over a temporary store; the
Belegwerk is a fake door answering instructions, cite, read and papers out of
one document, so nothing here reaches the network or the real store.  Most
tests run over the phase-1 file store of test_door_ingest.py; one class runs
the same entries over a Dolt database imported from fixture_sets, the path
the real store takes (one act, one commit, the backup after it).
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
from door import cli, ingest  # noqa: E402
from door import store as store_module  # noqa: E402
from werkbank import entry, entry_page  # noqa: E402
from werkbank import server as werkbank_server  # noqa: E402

import test_door_ingest as base  # noqa: E402

VIEWER = "http://127.0.0.1:8791"
TRACE = "20260927-fake0001"
DOC_TEXT = (
    "Am Anfang steht ein erster Satz. Dann kommt ein zweiter Satz. "
    + base.QUOTE
    + " Danach folgt ein weiterer Satz. Und am Ende noch einer."
)
START = DOC_TEXT.index(base.QUOTE)
END = START + len(base.QUOTE)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class FakeBelegwerk:
    """The Belegwerk's door for one document: instructions, cite, read, papers."""

    def __init__(self, docs: dict | None = None):
        self.docs = docs if docs is not None else {base.DOC: DOC_TEXT}
        self.calls: list = []
        self.trace = None

    def call(self, tool: str, **args):
        self.calls.append((tool, args))
        if tool == "instructions":
            return {"section": "all", "text": "…", "trace_id": TRACE}
        if tool == "papers":
            return {"papers": [
                {"doc_id": doc, "year": 2020, "title": "Ein erfundenes Messlabor",
                 "authors": [{"lastName": "Example"}]}
                for doc in args["doc_ids"] if doc in self.docs
            ]}
        text = self.docs[args["doc_id"]]
        if tool == "cite":
            start, end = args["expected_start"], args["expected_end"]
            found = text[start:end] == args["quote"]
            return {
                "found": found,
                "status": "verified" if found else "not_found",
                "route": "native",
                "citation": "Example (2020), S. 633",
                "source": {"pdf_sha256": "a" * 64, "route": "native"},
                "locators": [{"text_start": start, "text_end": end,
                              "printed_pages": ["633"], "exact": True}] if found else [],
            }
        if tool == "read":
            start, end = args["start"], args["end"]
            left, right = max(0, start - 60), min(len(text), end + 60)
            return {"text": text[left:right], "selection_start_in_text": start - left,
                    "selection_end_in_text": end - left}
        raise AssertionError(f"the fake Belegwerk was asked for {tool!r}")


class DeadBelegwerk:
    def call(self, tool: str, **args):
        raise ConnectionRefusedError("[Errno 61] Connection refused")


def passage(quote: str = base.QUOTE, start: int = START, end: int = END) -> dict:
    return {"doc_id": base.DOC, "text_start": start, "text_end": end, "quote": quote}


def record(text: str = "Schatten kann dem Wachstum empfindlicher Farne dienen.", **extra) -> dict:
    out = {
        "text": text,
        "text_lang": "de",
        "belege": [passage()],
        "origin": "Beleg-Viewer, markiert in zot_testdocument0001, 2026-09-27",
    }
    out.update(extra)
    return out


def fragment(value: dict) -> str:
    raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class EntryServer:
    """A Werkbank over `root` with the fake Belegwerk, on a free port."""

    def start_server(self, root: Path, belegwerk) -> None:
        self.belegwerk = belegwerk
        self.port = free_port()
        bench = werkbank_server.Werkbank(
            root, VIEWER, Path("aussagewerk.py"), root, belegwerk=lambda: self.belegwerk
        )
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", self.port), werkbank_server.make_handler(bench, self.port)
        )
        self.server.RequestHandlerClass.log_message = lambda *args: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path: str, body=None, headers: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        sent = {"Content-Type": "application/json", "X-Werkbank": "1"} if body is not None else {}
        sent.update(headers or {})
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=sent)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                raw = response.read().decode("utf-8")
                return response.status, (json.loads(raw) if body is not None else raw)
        except urllib.error.HTTPError as error:
            with error:
                raw = error.read().decode("utf-8")
            return error.code, (json.loads(raw) if body is not None else raw)

    def check(self, value: dict):
        return self.request("/api/neu/pruefen", {"record": value})

    def enter(self, value: dict, ziel: str, sitzung: str = "sitzung-0001"):
        return self.request("/api/neu/eintragen", {"record": value, "ziel": ziel, "sitzung": sitzung})


def unchanged(root: Path) -> dict:
    """Every byte of the store except the waiting room's lock file, which a write creates."""
    return {
        name: data for name, data in base.snapshot(root).items()
        if name != "waiting/.waiting.lock"
    }


class EntryTest(EntryServer, unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        (self.root / "waiting").mkdir()
        self.start_server(self.root, FakeBelegwerk())

    def inbox_files(self) -> list:
        return sorted((self.root / "inbox").glob("ingest_*.jsonl"))

    def written(self) -> list:
        return [
            json.loads(line)
            for path in self.inbox_files()
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]

    def door_rulings(self) -> list:
        return sorted((self.root / "checks").glob("rulings_door_*.jsonl"))

    # --- the page --------------------------------------------------------------

    def test_the_page_is_a_shell_with_the_script_and_three_destinations(self):
        status, page = self.request("/neu")
        self.assertEqual(status, 200)
        self.assertIn("Neue Aussage", page)
        self.assertIn("werkbankNeu", page)
        self.assertIn("/api/neu/pruefen", page)
        for ziel in entry.ZIELE:
            self.assertIn(f'data-ziel="{ziel}" disabled', page)
        # The Beleg look of a list page: the same classes, built by the script.
        for css in ('"details", "beleg"', '"summary", "source"', '"context pre"', '"context post"', '"locator"'):
            self.assertIn(css, entry_page.ENTRY_SCRIPT)

    # --- pruefen: a read -------------------------------------------------------

    def test_pruefen_verifies_every_beleg_and_shows_work_pages_and_context(self):
        before = unchanged(self.root)
        status, answer = self.check(record())
        self.assertEqual(status, 200, answer)
        self.assertTrue(answer["ok"], answer)
        self.assertFalse(answer["blocked"])
        [beleg] = answer["belege"]
        self.assertTrue(beleg["verified"])
        self.assertEqual(beleg["work"], "Example (2020). Ein erfundenes Messlabor")
        self.assertEqual(beleg["printed_pages"], ["633"])
        self.assertEqual(beleg["pages"], "S. 633")
        self.assertEqual(beleg["quote"], base.QUOTE)
        self.assertIn("zweiter Satz", beleg["context"]["pre"])
        self.assertIn("weiterer Satz", beleg["context"]["post"])
        self.assertEqual(beleg["viewer_link"], f"{VIEWER}/viewer/{base.DOC}#stelle={START}:{END}")
        self.assertEqual(unchanged(self.root), before)
        tools = [tool for tool, _ in self.belegwerk.calls]
        self.assertEqual(tools.count("instructions"), 1)
        self.assertIn("cite", tools)
        self.assertIn("read", tools)

    def test_pruefen_lists_similar_statements_as_information(self):
        same = base.INBOX_SEED[0]["text"]
        status, answer = self.check(record(text=same))
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["similar"][0]["id"], "S-7")
        self.assertEqual(answer["similar"][0]["mark"], "same")
        status, answer = self.check(record(text="Der Sicherheits-Sollwert bestimmt die benötigte Sicherheit."))
        self.assertIn("S-1", [item["id"] for item in answer["similar"]])
        near = next(item for item in answer["similar"] if item["id"] == "S-1")
        self.assertEqual(near["mark"], "near")
        self.assertGreaterEqual(len(near["words"]), 2)

    def test_a_failing_beleg_blocks_entry_with_a_clear_message(self):
        bad = record(belege=[passage(quote=base.QUOTE.replace("Reservoir", "Vorrat"))])
        status, answer = self.check(bad)
        self.assertEqual(status, 200, answer)
        self.assertFalse(answer["ok"])
        self.assertTrue(answer["blocked"])
        self.assertFalse(answer["belege"][0]["verified"])
        self.assertIn("Beleg 1 ist nicht bestätigt", answer["problems"][0])
        before = unchanged(self.root)
        status, answer = self.enter(bad, "attested")
        self.assertEqual(status, 422, answer)
        self.assertIn("Beleg 1 ist nicht bestätigt", " ".join(answer["problems"]))
        self.assertEqual(unchanged(self.root), before)

    def test_a_record_with_a_key_outside_the_hand_over_is_refused(self):
        status, answer = self.check(record(statement_author="llm"))
        self.assertEqual(status, 200)
        self.assertTrue(answer["blocked"])
        self.assertIn("Unbekannte Felder", answer["problems"][0])
        status, answer = self.enter(record(supports=["S-1"]), "attested")
        self.assertEqual(status, 400)
        self.assertEqual(self.inbox_files(), [])

    def test_a_record_without_a_beleg_is_refused(self):
        status, answer = self.check(record(belege=[]))
        self.assertTrue(answer["blocked"])
        self.assertIn("Kein Beleg", answer["problems"][0])

    def test_the_endpoints_take_nothing_without_the_werkbank_header_or_from_elsewhere(self):
        status, _ = self.request("/api/neu/pruefen", {"record": record()}, {"X-Werkbank": "0"})
        self.assertEqual(status, 403)
        status, _ = self.request(
            "/api/neu/eintragen", {"record": record(), "ziel": "attested", "sitzung": "sitzung-0001"},
            {"Origin": "https://example.org"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(self.inbox_files(), [])

    def test_an_unreachable_belegwerk_is_said_and_nothing_is_written(self):
        self.belegwerk = DeadBelegwerk()
        status, answer = self.check(record())
        self.assertEqual(status, 503, answer)
        self.assertIn("Belegwerk", answer["error"])
        status, answer = self.enter(record(), "attested")
        self.assertIn(status, (422, 503), answer)
        self.assertEqual(self.inbox_files(), [])

    # --- eintragen: three destinations ------------------------------------------

    def test_attested_enters_mzs_statement_and_reads_it_back(self):
        status, answer = self.enter(record(), "attested")
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["id"], answer["status"]), ("S-8", "attested"))
        statement = answer["statement"]
        self.assertEqual(statement["text"], record()["text"])
        self.assertEqual(statement["statement_author"], "mz")
        self.assertIn("Beleg-Viewer, markiert", statement["origin"])
        self.assertIn("from werkbank-neu", statement["origin"])
        self.assertEqual(statement["belege"][0]["work"], "Example (2020). Ein erfundenes Messlabor")
        self.assertEqual(statement["belege"][0]["printed_pages"], ["633"])
        [written] = self.written()
        self.assertEqual(written["status"], "attested")
        [rulings] = self.door_rulings()
        self.assertEqual(json.loads(rulings.read_text("utf-8"))["id"], "S-8")
        self.assertEqual(answer["integrity"], "integrity: OK")

    def test_proposed_enters_under_mzs_hand_without_a_ruling(self):
        status, answer = self.enter(record(), "proposed")
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["id"], answer["status"]), ("S-8", "proposed"))
        self.assertEqual(answer["statement"]["statement_author"], "mz")
        self.assertEqual(self.written()[0]["status"], "proposed")
        self.assertEqual(self.door_rulings(), [])

    def test_warteraum_publishes_a_one_draft_list_and_answers_with_its_link(self):
        status, answer = self.enter(record(), "warteraum")
        self.assertEqual(status, 200, answer)
        name = answer["liste"]
        self.assertRegex(name, r"^viewer-\d{8}-\d{6}\.md$")
        self.assertEqual(answer["werkbank_url"], f"http://127.0.0.1:{self.port}/liste/{name}")
        self.assertEqual(answer["draft_url"], answer["werkbank_url"] + "#V1")
        text = (self.root / "waiting" / name).read_text(encoding="utf-8")
        block = text.split("```jsonl\n", 1)[1].split("```", 1)[0]
        [draft] = [json.loads(line) for line in block.splitlines() if line.strip()]
        self.assertEqual(draft["label"], "V1")
        self.assertEqual(draft["proposed"], "mz")
        self.assertEqual(draft["origin"], record()["origin"])
        self.assertEqual(draft["belege"], record()["belege"])
        self.assertEqual(draft["text"], record()["text"])
        self.assertTrue(text.startswith("# Schatten kann dem Wachstum"))
        self.assertEqual(self.inbox_files(), [])
        status, page = self.request(f"/liste/{name}")
        self.assertEqual(status, 200)
        self.assertIn('id="V1"', page)

    def test_mzs_corrected_sentence_is_what_enters(self):
        corrected = record(text="Schatten kann, so Example, dem Wachstum empfindlicher Farne dienen.")
        status, answer = self.enter(corrected, "attested")
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.written()[0]["text"], corrected["text"])

    def test_attested_is_refused_where_the_door_would_enter_a_proposed_merge(self):
        same = record(text=base.STATEMENTS[1]["text"])
        status, answer = self.enter(same, "attested")
        self.assertEqual(status, 422, answer)
        self.assertIn("Zusammenführung", answer["error"])
        self.assertEqual(self.inbox_files(), [])
        status, answer = self.enter(same, "proposed", sitzung="sitzung-0002")
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.written()[0]["merge_candidate"]["target_id"], "S-2")

    def test_a_malformed_request_is_refused(self):
        self.assertEqual(self.enter(record(), "irgendwohin")[0], 400)
        self.assertEqual(self.enter(record(), "attested", sitzung="x")[0], 400)
        status, _ = self.request("/api/neu/pruefen", {"text": "kein record"})
        self.assertEqual(status, 400)
        self.assertEqual(self.inbox_files(), [])

    # --- the double-click guard ---------------------------------------------------

    def test_a_second_click_returns_the_first_result_and_performs_no_act(self):
        first = self.enter(record(), "attested")
        second = self.enter(record(), "attested")
        self.assertEqual(first[0], 200, first)
        self.assertEqual(second[0], 200, second)
        self.assertFalse(first[1]["wiederholt"])
        self.assertTrue(second[1]["wiederholt"])
        self.assertEqual(first[1]["id"], second[1]["id"])
        self.assertEqual(len(self.written()), 1)

    def test_two_clicks_at_once_make_one_act(self):
        answers = []

        def click():
            answers.append(self.enter(record(), "warteraum"))

        threads = [threading.Thread(target=click) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([status for status, _ in answers], [200, 200], answers)
        self.assertEqual(sorted(a["wiederholt"] for _, a in answers), [False, True])
        self.assertEqual(len({a["liste"] for _, a in answers}), 1)
        self.assertEqual(len(list((self.root / "waiting").glob("viewer-*.md"))), 1)

    def test_a_second_destination_in_the_same_session_is_refused(self):
        self.assertEqual(self.enter(record(), "proposed")[0], 200)
        status, answer = self.enter(record(), "attested")
        self.assertEqual(status, 409, answer)
        self.assertEqual(len(self.written()), 1)

    def test_a_new_session_meets_the_doors_own_duplicate_check(self):
        self.assertEqual(self.enter(record(), "attested")[0], 200)
        status, answer = self.enter(record(), "attested", sitzung="sitzung-0002")
        self.assertEqual(status, 422, answer)
        self.assertIn("schon als S-8", answer["error"])
        self.assertEqual(len(self.written()), 1)


@unittest.skipUnless(shutil.which(store_module.DOLT), f"no dolt binary at {store_module.DOLT}")
class DatabaseEntryTest(EntryServer, unittest.TestCase):
    """The same entries over a Dolt database: one act, one commit, the backup after it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        master = fixture_sets.build(Path(cls.tmp.name) / "master")
        ids = Path(cls.tmp.name) / "ids.txt"
        ids.write_text("S-1\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(master), "import-files", "--ids-file", str(ids), "--write"])
        assert code == 0, out.getvalue() + err.getvalue()
        cls.master = master

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self) -> None:
        where = tempfile.TemporaryDirectory()
        self.addCleanup(where.cleanup)
        self.root = Path(where.name) / "stores"
        shutil.copytree(self.master, self.root)
        text = fixture_sets.DOCS["doc_one"]["text"]
        self.quote = fixture_sets.QUOTE_ONE
        start = text.index(self.quote)
        self.passage = {"doc_id": "doc_one", "text_start": start,
                        "text_end": start + len(self.quote), "quote": self.quote}
        self.start_server(self.root, FakeBelegwerk({"doc_one": text}))

    def log(self) -> list:
        return store_module.dolt_rows(
            self.root, "SELECT `commit_hash`, `message` FROM `dolt_log`", ("commit_hash", "message")
        )

    def test_attested_is_one_commit_with_its_ruling_and_the_backup_after_it(self):
        before = len(self.log())
        err = io.StringIO()
        with redirect_stderr(err):
            status, answer = self.enter(
                {"text": "Der Sollwert gibt die benötigte Sicherheit vor.", "text_lang": "de",
                 "belege": [self.passage], "origin": "Beleg-Viewer"},
                "attested",
            )
        self.assertEqual(status, 200, answer)
        log = self.log()
        self.assertEqual(len(log), before + 1)
        self.assertEqual(log[0]["commit_hash"], answer["commit"])
        self.assertEqual(
            log[0]["message"], f"ingest: 1 statements by mz from werkbank-neu · trace {TRACE}"
        )
        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        rulings = store_module.dolt_rows(
            self.root,
            f"SELECT `statement_id` FROM `rulings` WHERE `sitting` = '{sitting}'",
            ("statement_id",),
        )
        self.assertEqual(rulings, [{"statement_id": answer["id"]}])
        self.assertIn("door ingest", answer["statement"]["origin"])
        self.assertIn("by mz", answer["statement"]["origin"])
        entered_by = store_module.dolt_rows(
            self.root,
            f"SELECT `entered_by` FROM `statements` WHERE `id` = '{answer['id']}'",
            ("entered_by",),
        )
        self.assertEqual(entered_by, [{"entered_by": "mz"}])
        self.assertTrue((self.root / store_module.DUMP_FILE).is_file())
        self.assertIn("backup: dump aussagewerk.sql", err.getvalue())

    def test_proposed_is_one_commit_without_a_ruling(self):
        before = len(self.log())
        with redirect_stderr(io.StringIO()):
            status, answer = self.enter(
                {"text": "Der Sollwert gibt vielleicht die benötigte Sicherheit vor.",
                 "belege": [self.passage]},
                "proposed",
            )
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["status"], "proposed")
        log = self.log()
        self.assertEqual(len(log), before + 1)
        self.assertIn("by mz, status proposed, from werkbank-neu", log[0]["message"])
        rulings = store_module.dolt_rows(
            self.root,
            f"SELECT `statement_id` FROM `rulings` WHERE `statement_id` = '{answer['id']}'",
            ("statement_id",),
        )
        self.assertEqual(rulings, [])


class FragmentTest(unittest.TestCase):
    def test_the_fragment_form_is_base64url_without_padding(self):
        value = record(text="Kürbisse übersteigen die Größe.")
        encoded = fragment(value)
        self.assertNotIn("=", encoded)
        self.assertNotIn("+", encoded)
        padded = encoded + "=" * (-len(encoded) % 4)
        self.assertEqual(json.loads(base64.urlsafe_b64decode(padded)), value)


if __name__ == "__main__":
    unittest.main()
