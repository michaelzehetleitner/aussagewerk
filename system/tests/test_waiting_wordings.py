"""A draft's Fassungen (door/waiting_wordings.py): reword, status, lapse, entry.

The small store of test_door_ingest.py and its fake Belegwerk door; nothing
here reaches the network.  The list is the one of test_door_lists.py: M23
(two Belege, proposed agent_text), Z1 and Z2.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import cli, ingest, lists, waiting, waiting_wordings  # noqa: E402
from door.store import StoreError  # noqa: E402
from door.waiting_revision import read_list_state, revise_waiting_list  # noqa: E402
from door.waiting_submission import read_waiting_status  # noqa: E402

import test_door_ingest as base  # noqa: E402
from test_door_lists import draft, note_text  # noqa: E402

NEW = "Vereinsmitglieder ärgern sich, sobald ein Mitglied ein Beet des Vereins zertritt."


class WordingsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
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
        self.by_label = {d["label"]: d for d in self.drafts}
        self.file = waiting_wordings.wordings_path(self.list_path)

    # --- helpers ----------------------------------------------------------------

    def request(self, **changes) -> dict:
        body = {
            "name": "kapitel32", "label": "M23", "based_on": 1, "text": NEW,
            "by": "mz", "where": "viewer", "where_detail": "note example-garten",
        }
        body.update(changes)
        return {key: value for key, value in body.items() if value is not None}

    def reword(self, write=True, **changes) -> dict:
        return waiting_wordings.reword_draft(self.root, self.request(**changes), write=write)

    def lines(self) -> list:
        if not self.file.exists():
            return []
        return [json.loads(line) for line in self.file.read_text(encoding="utf-8").splitlines()]

    def mark(self, label: str, **answer) -> dict:
        answer = {"label": label, "enter": True, **answer}
        return lists.append_answer(lists.answers_path(self.list_path), answer, self.by_label)

    def status(self) -> dict:
        return read_waiting_status(self.root, self.list_path.name)

    def draft_status(self, label: str) -> dict:
        return next(d for d in self.status()["drafts"] if d["label"] == label)

    def ingest(self, extra: list[str]) -> tuple[int, str]:
        parser = argparse.ArgumentParser(prog="aussagewerk")
        parser.add_argument("--store", type=Path, default=self.root)
        ingest.register(parser.add_subparsers(dest="command", required=True))
        args = parser.parse_args(["ingest", str(self.list_path)] + extra)
        out = io.StringIO()
        with redirect_stdout(out):
            code = ingest.run(args, door=base.FakeDoor())
        return code, out.getvalue()

    def dry_run(self) -> dict:
        code, out = self.ingest(["--answers", "--by", "mz", "--json"])
        return json.loads(out)

    def written(self) -> list:
        files = sorted((self.root / "inbox").glob("ingest_*.jsonl"))
        return [
            json.loads(line)
            for path in files
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    # --- reword -------------------------------------------------------------------

    def test_a_preview_writes_nothing_and_names_the_next_fassung(self):
        before = base.snapshot(self.root)
        result = self.reword(write=False)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "ready")
        self.assertEqual(result["wording"]["wording"], 2)
        self.assertEqual(result["current"]["wording"], 1)
        self.assertEqual(base.snapshot(self.root), before)

    def test_a_new_fassung_is_one_appended_line_and_the_list_stays_byte_for_byte(self):
        original = self.list_path.read_bytes()
        result = self.reword()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "written")
        self.assertEqual(self.list_path.read_bytes(), original)
        [line] = self.lines()
        self.assertEqual(list(line), list(waiting_wordings.LINE_KEYS))
        self.assertEqual(
            {k: line[k] for k in ("label", "wording", "text", "text_lang", "by", "where")},
            {"label": "M23", "wording": 2, "text": NEW, "text_lang": "de",
             "by": "mz", "where": "viewer"},
        )
        self.assertEqual(line["where_detail"], "note example-garten")
        self.assertRegex(line["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(result["current_state"]["wordings"], 1)

    def test_status_shows_the_current_fassung_and_the_whole_history(self):
        self.reword()
        self.reword(based_on=2, text=NEW + " Zweite.", by="agent", where="thread",
                    where_detail="Thread Gartenbau")
        item = self.draft_status("M23")
        self.assertEqual(item["text"], NEW + " Zweite.")
        self.assertEqual(item["text_lang"], "de")
        self.assertEqual(item["wording"], 3)
        self.assertEqual(item["record"]["text"], self.drafts[0]["text"], "the original stays")
        self.assertEqual([w["wording"] for w in item["wordings"]], [1, 2, 3])
        first = item["wordings"][0]
        self.assertEqual(
            (first["text"], first["by"], first["where"], first["at"]),
            (self.drafts[0]["text"], "agent", None, None),
        )
        self.assertEqual([w["by"] for w in item["wordings"][1:]], ["mz", "agent"])
        self.assertEqual(self.status()["current_state"]["wordings"], 2)
        untouched = self.draft_status("Z1")
        self.assertEqual((untouched["wording"], len(untouched["wordings"])), (1, 1))

    def test_a_fassung_on_an_outdated_one_is_refused_and_hands_back_the_newer(self):
        self.assertTrue(self.reword()["ok"])
        before = base.snapshot(self.root)
        result = self.reword(text="Eine andere Fassung.", where="werkbank")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "conflict")
        self.assertEqual(result["current"]["wording"], 2)
        self.assertEqual(result["current"]["text"], NEW)
        self.assertEqual(base.snapshot(self.root), before)

    def test_two_writers_on_the_same_fassung_one_wins(self):
        texts = [NEW + " A.", NEW + " B."]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda text: self.reword(text=text), texts))
        self.assertEqual(sorted(r["state"] for r in results), ["conflict", "written"])
        self.assertEqual(len(self.lines()), 1)

    def test_the_same_sentence_writes_nothing(self):
        result = self.reword(text=self.drafts[0]["text"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "unchanged")
        self.assertFalse(self.file.exists())

    def test_the_language_is_part_of_a_fassung_and_defaults_to_the_current(self):
        self.reword(text="Club members get annoyed.", text_lang="en")
        self.assertEqual(self.lines()[0]["text_lang"], "en")
        self.reword(based_on=2, text="Club members get annoyed at trampled beds.")
        self.assertEqual(self.lines()[1]["text_lang"], "en")

    def test_malformed_requests_are_refused_before_anything_is_read(self):
        for changes in (
            {"by": "claude"}, {"where": "chat"}, {"text": "  "}, {"text_lang": "fr"},
            {"based_on": 0}, {"based_on": True}, {"label": "M 23"}, {"name": "../x"},
            {"where_detail": 7},
        ):
            with self.subTest(changes=changes):
                result = self.reword(**changes)
                self.assertFalse(result["ok"])
                self.assertEqual(result["state"], "invalid")
        result = waiting_wordings.reword_draft(self.root, {**self.request(), "extra": 1})
        self.assertIn("unknown reword keys: extra", result["problems"])
        self.assertFalse(self.file.exists())

    def test_closed_replaced_entered_missing_and_harvested_drafts_take_no_fassung(self):
        state = read_list_state(self.list_path)
        revised = revise_waiting_list(
            self.root,
            {
                "name": "kapitel32", "expected_state": state,
                "replace": [{"label": "Z1", "record": draft("Z1b", "Neu.", belege=1)}],
                "close": [{"label": "Z2", "reason": "Auf Owners Wort geschlossen."}],
            },
            write=True, door=base.FakeDoor(),
        )
        self.assertTrue(revised["ok"], revised)
        self.assertEqual(self.reword(label="Z1")["state"], "refused")
        self.assertEqual(self.reword(label="Z2")["state"], "refused")
        self.assertEqual(self.reword(label="Q9")["state"], "missing")
        self.assertEqual(self.reword(name="nirgends")["state"], "missing")
        self.mark("M23", belege=[1])
        code, out = self.enter()
        self.assertEqual(code, 0, out)
        entered = self.reword()
        self.assertEqual(entered["state"], "refused")
        self.assertIn("korrigieren", " ".join(entered["problems"]))
        self.assertFalse(self.file.exists())

    def test_a_harvested_list_takes_no_fassung(self):
        (self.root / "harvested").mkdir()
        self.list_path.rename(self.root / "harvested" / self.list_path.name)
        result = self.reword()
        self.assertEqual(result["state"], "refused")

    def test_a_tampered_fassungen_file_is_named_and_refuses(self):
        self.file.write_text('{"label": "M23", "wording": 5}\n', encoding="utf-8")
        self.assertEqual(self.reword()["state"], "invalid")
        status = self.status()
        self.assertFalse(status["ok"])
        self.assertIn("wordings.jsonl line 1", " ".join(status["problems"]))

    def test_a_separator_inside_a_sentence_stays_one_line(self):
        self.reword(text="Erster Teil\u2028zweiter Teil.")
        self.assertEqual(len(self.file.read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(self.lines()[0]["text"], "Erster Teil\u2028zweiter Teil.")

    def test_the_command_line_reads_the_request_and_writes_only_with_write(self):
        request = Path(self.tmp.name) / "reword.json"
        request.write_text(json.dumps(self.request(where="thread", by="agent")), encoding="utf-8")
        base_args = ["--store", str(self.root), "waiting", "reword", str(request), "--json"]
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(base_args)
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["state"], "ready")
        self.assertFalse(self.file.exists())
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(base_args + ["--write"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["state"], "written")
        self.assertEqual(self.lines()[0]["by"], "agent")

    # --- the room and the revision guard --------------------------------------------

    def test_the_waiting_room_knows_the_fassungen_file(self):
        self.reword()
        self.assertEqual(waiting.kind_of(self.file), waiting.WORDINGS)
        kinds = {note["name"]: note["kind"] for note in waiting.read_waiting_room(self.root)["notes"]}
        self.assertEqual(kinds[self.file.name], "wordings")

    def test_a_newer_fassung_refuses_a_list_update_based_on_the_state_before(self):
        state = read_list_state(self.list_path)
        self.reword()
        result = revise_waiting_list(
            self.root,
            {"name": "kapitel32", "expected_state": state,
             "close": [{"label": "Z2", "reason": "x"}]},
            write=True, door=base.FakeDoor(),
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "conflict")

    # --- marks --------------------------------------------------------------------------

    def test_an_answer_carries_the_fassung_it_was_made_on(self):
        written = self.mark("M23", belege=[1], wording=2)
        self.assertEqual(written["wording"], 2)
        with self.assertRaises(StoreError):
            self.mark("M23", wording=0)
        with self.assertRaises(StoreError):
            self.mark("M23", wording=True)
        legacy = self.mark("Z1", belege=[1])
        self.assertNotIn("wording", legacy)

    def test_an_agent_fassung_lets_the_mark_to_enter_lapse_until_mz_marks_again(self):
        self.mark("M23", belege=[1], wording=1)
        self.reword(by="agent", where="thread")
        self.assertTrue(self.draft_status("M23")["mark_lapsed"])
        summary = self.dry_run()["say_so"]
        self.assertEqual(summary["mark_lapsed"], ["M23"])
        self.assertEqual(summary["to_enter"], [])
        self.mark("M23", belege=[1], wording=2)
        self.assertFalse(self.draft_status("M23")["mark_lapsed"])
        self.assertEqual(self.dry_run()["say_so"]["to_enter"], ["M23"])

    def test_mz_s_own_later_fassung_keeps_his_mark(self):
        self.mark("M23", belege=[1])
        self.reword(by="mz", where="forschungsbank")
        self.assertFalse(self.draft_status("M23")["mark_lapsed"])
        self.assertEqual(self.dry_run()["say_so"]["to_enter"], ["M23"])

    # --- entry --------------------------------------------------------------------------

    def enter(self) -> tuple[int, str]:
        state = self.dry_run()["list_state"]
        return self.ingest(
            ["--answers", "--by", "mz", "--write", "--expected-state", json.dumps(state)]
        )

    def test_the_latest_fassung_enters_and_the_origin_names_it(self):
        self.reword()
        self.mark("M23", belege=[1], wording=2)
        code, out = self.enter()
        self.assertEqual(code, 0, out)
        [record] = self.written()
        self.assertEqual(record["text"], NEW)
        self.assertIn("list kapitel32.md, draft M23, Fassung 2", record["origin"])
        self.assertEqual(record["statement_author"], "mz")

    def test_the_write_needs_the_dry_run_s_state_and_refuses_a_newer_fassung(self):
        self.mark("M23", belege=[1])
        with self.assertRaises(StoreError):
            self.ingest(["--answers", "--by", "mz", "--write"])
        state = self.dry_run()["list_state"]
        self.reword()
        before = base.snapshot(self.root)
        with self.assertRaises(StoreError) as caught:
            self.ingest(
                ["--answers", "--by", "mz", "--write", "--expected-state", json.dumps(state)]
            )
        self.assertIn("wordings 0 → 1", str(caught.exception))
        self.assertEqual(base.snapshot(self.root), before)
        with self.assertRaises(StoreError):
            self.ingest(["--answers", "--by", "mz", "--write", "--expected-state", "{}"])

    def test_the_fassungen_move_with_the_list_and_not_before(self):
        self.reword()
        self.mark("M23", belege=[1], wording=2)
        self.assertEqual(self.enter()[0], 0)
        self.assertTrue(self.file.exists(), "a partial entry leaves the Fassungen with the list")
        self.mark("Z1", belege=[1])
        self.mark("Z2", similar=["S-1"])
        code, out = self.enter()
        self.assertEqual(code, 0, out)
        self.assertFalse(self.file.exists())
        harvested = self.root / "harvested" / self.file.name
        self.assertTrue(harvested.exists())
        self.assertIn("its Fassungen moved with it", out)
        status = read_waiting_status(self.root, self.list_path.name)
        self.assertEqual(status["state"], "harvested")
        m23 = next(d for d in status["drafts"] if d["label"] == "M23")
        self.assertEqual(m23["wording"], 2, "the history is read beside the harvested list")

    def test_ingest_takes_no_fassungen_file(self):
        self.reword()
        parser = argparse.ArgumentParser(prog="aussagewerk")
        parser.add_argument("--store", type=Path, default=self.root)
        ingest.register(parser.add_subparsers(dest="command", required=True))
        args = parser.parse_args(["ingest", str(self.file), "--by", "mz"])
        with self.assertRaises(StoreError):
            ingest.run(args, door=base.FakeDoor())

    # --- the in-process entry (the Werkbank's Eintragen) ---------------------------

    def test_enter_list_refuses_a_changed_state_or_selection_and_writes_nothing(self):
        self.mark("M23", belege=[1])
        state = read_list_state(self.list_path)
        self.reword(by="mz", where="werkbank")
        before = base.snapshot(self.root)
        result = ingest.enter_list(
            self.root, self.list_path, expected_state=state,
            expected_selection={"M23": 1}, doors=base.FakeDoor,
        )
        self.assertEqual(result["state"], "changed")
        self.assertEqual(result["changes"]["state"], [{"key": "wordings", "was": 0, "now": 1}])
        self.assertEqual(result["changes"]["selection"]["reworded"], ["M23"])
        self.assertEqual(base.snapshot(self.root), before)

    def test_enter_list_enters_what_the_page_showed_once(self):
        self.reword()
        self.mark("M23", belege=[2], similar=["S-2"], note="Meine Lesart.", wording=2)
        state = read_list_state(self.list_path)
        dry = ingest.enter_list(
            self.root, self.list_path, expected_state=state,
            expected_selection={"M23": 2}, doors=base.FakeDoor, write=False,
        )
        self.assertEqual(dry["state"], "ready", dry)
        self.assertFalse(self.written())
        result = ingest.enter_list(
            self.root, self.list_path, expected_state=state,
            expected_selection={"M23": 2}, doors=base.FakeDoor,
        )
        self.assertEqual(result["state"], "entered", result)
        [entered] = result["entered"]
        self.assertEqual((entered["label"], entered["wording"]), ("M23", 2))
        [record] = self.written()
        self.assertEqual((record["id"], record["text"], record["status"]), (entered["id"], NEW, "attested"))
        self.assertEqual(record["statement_links"], [{"type": "supports", "target": "S-2"}])
        self.assertEqual(list(lists.entered_labels(self.list_path)), ["M23"])
        again = ingest.enter_list(
            self.root, self.list_path, expected_state=state,
            expected_selection={"M23": 2}, doors=base.FakeDoor,
        )
        self.assertEqual(again["state"], "changed", "the same page's state is stale after the act")
        self.assertEqual(len(self.written()), 1)

    def test_enter_list_with_nothing_marked_enters_nothing(self):
        result = ingest.enter_list(
            self.root, self.list_path, expected_state=read_list_state(self.list_path),
            expected_selection={}, doors=base.FakeDoor,
        )
        self.assertEqual(result["state"], "nothing")
        self.assertFalse(self.written())


if __name__ == "__main__":
    unittest.main()
