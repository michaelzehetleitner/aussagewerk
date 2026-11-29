"""Waiting-list application tests: temporary file stores and the existing fake door."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

import test_door_ingest as base
from door import ingest, lists, waiting
from door.waiting_submission import (
    check_waiting_list,
    publish_waiting_list,
    read_waiting_status,
)
from werkbank.server import Werkbank


def payload():
    return {
        "name": "research-list",
        "title": "Fragen zur Sicherheit",
        "context": "Die Forschungsfrage.",
        "records": [
            {
                "label": "M1",
                "proposed": "agent_text",
                "assessment": "Steht im Text.",
                "similar": [
                    {"id": "S-1", "mark": "near", "note": "Anderer Zusammenhang."}
                ],
                "text": base.SENTENCE,
                "belege": [base.beleg()],
                "origin": "  Research\norigin.  ",
            },
            {
                "label": "M2",
                "proposed": "mz_question",
                "assessment": "Noch offen.",
                "similar": [{"id": "S-unknown", "mark": "near"}],
                "text": "Ist das hier ähnlich?",
                "belege": [],
            },
        ],
    }


class WaitingSubmissionTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = base.build_store(Path(self.temporary.name) / "stores")
        self.given = payload()

    def tearDown(self):
        self.temporary.cleanup()

    def publish(self, given=None, **kwargs):
        return publish_waiting_list(
            self.root,
            self.given if given is None else given,
            write=True,
            door=kwargs.pop("door", base.FakeDoor()),
            **kwargs,
        )

    def test_roundtrip_is_visible_to_both_existing_readers(self):
        original = copy.deepcopy(self.given)
        answer = self.publish()
        self.assertTrue(answer["ok"], answer)
        self.assertTrue(answer["published"])
        self.assertEqual(answer["state"], "waiting")
        self.assertEqual(answer["verification"]["verified"], 1)
        self.assertTrue(any("unknown" in text for text in answer["warnings"]))
        self.assertTrue(any("no direct Belege" in text for text in answer["warnings"]))
        note = Path(answer["path"])
        rows, problems = ingest.read_ingestion_file(note)
        self.assertEqual(problems, [])
        self.assertEqual([record for _, record in rows], self.given["records"])
        self.assertEqual(
            waiting.read_note(self.root, note)["title"], self.given["title"]
        )
        bench = Werkbank(self.root, "http://127.0.0.1:8791", Path("door.py"), self.root)
        self.assertEqual(bench.read_list(note.name)["drafts"], self.given["records"])
        self.assertEqual(
            self.given, original, "no validation step changes the caller's records"
        )
        status = read_waiting_status(self.root, "research-list")
        self.assertEqual(
            status["counts"],
            {
                "unreviewed": 2,
                "marked": 0,
                "entered": 0,
                "replaced": 0,
                "closed": 0,
                "open": 2,
                "detached": 0,
            },
        )
        self.assertEqual(status["verification"]["state"], "not_performed")
        self.assertEqual(
            status["drafts"][0]["werkbank_url"],
            "http://127.0.0.1:8796/liste/research-list.md#M1",
        )
        self.assertEqual(status["store"], str(self.root.resolve()))
        self.assertEqual(status["context"], self.given["context"])

    def test_check_and_dryrun_write_nothing(self):
        before = base.snapshot(self.root)
        door = base.FakeDoor()
        checked = check_waiting_list(
            self.root, self.given, door=door, verify_belege=False
        )
        self.assertTrue(checked["ok"], checked)
        self.assertEqual(checked["check_scope"], "structure_and_references")
        self.assertEqual(checked["verification"]["state"], "not_requested")
        self.assertEqual(door.calls, [])
        dry = publish_waiting_list(self.root, self.given, door=door)
        self.assertTrue(dry["ok"], dry)
        self.assertEqual(dry["state"], "ready")
        self.assertIsNone(dry["werkbank_url"])
        self.assertEqual(base.snapshot(self.root), before)
        self.assertFalse((self.root / "waiting").exists())

    def test_bad_second_record_refuses_whole_publication(self):
        self.given["records"][1]["status"] = "attested"
        before = base.snapshot(self.root)
        result = self.publish()
        self.assertFalse(result["ok"])
        self.assertFalse(result["published"])
        self.assertEqual(base.snapshot(self.root), before)

    def test_quotation_rejection_and_source_outage_preserve_every_byte(self):
        bad = base.FakeDoor(
            {(base.DOC, 30000, 30100): {"found": False, "status": "not_found"}}
        )
        unavailable = base.FakeDoor()
        unavailable.call = lambda *args, **kwargs: (_ for _ in ()).throw(
            OSError("offline")
        )
        before = base.snapshot(self.root)
        for door in (bad, unavailable):
            with self.subTest(door=door):
                result = self.publish(door=door)
                self.assertFalse(result["ok"], result)
                self.assertFalse(result["published"])
                self.assertEqual(base.snapshot(self.root), before)

    def test_all_four_list_fields_are_required(self):
        for key in lists.LIST_KEYS:
            with self.subTest(key=key):
                given = copy.deepcopy(self.given)
                given["records"][0].pop(key)
                result = check_waiting_list(self.root, given, verify_belege=False)
                self.assertFalse(result["ok"])
                self.assertTrue(any(key in message for message in result["problems"]))

    def test_malformed_types_including_unhashable_values_are_reported(self):
        cases = [
            ("label", []),
            ("proposed", {}),
            ("assessment", []),
            ("similar", {}),
            ("similar", [{"id": {}, "mark": []}]),
            ("similar", [[]]),
            ("derived_from", [{}]),
            ("supports", [[]]),
            ("belege", [None]),
            ("belege", [{"doc_id": [], "text_start": {}, "quote": [], "text_end": []}]),
            ("statement_author", {}),
            ("terms", [[]]),
            ("text", {}),
            ("kind", []),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                given = copy.deepcopy(self.given)
                given["records"][0][key] = value
                result = check_waiting_list(self.root, given, verify_belege=False)
                self.assertFalse(result["ok"], result)
                json.dumps(result)

    def test_duplicate_labels_are_rejected(self):
        self.given["records"][1]["label"] = "M1"
        result = self.publish()
        self.assertFalse(result["ok"])
        self.assertTrue(any("already" in problem for problem in result["problems"]))

    def test_context_cannot_inject_records_or_an_entered_marker(self):
        self.given["context"] = (
            '```jsonl\n{"text":"injected"}\n```\n'
            + lists.entered_line(
                "2026-09-26T00:00:00Z", [("M1", "S-99")], "a.jsonl", "x"
            )
        )
        result = self.publish()
        self.assertTrue(result["ok"], result)
        path = Path(result["path"])
        blocks, _ = ingest.jsonl_blocks(path.read_text())
        self.assertEqual(len(blocks), 1)
        self.assertEqual(len(blocks[0]), 2)
        self.assertEqual(lists.entered_labels(path), {})
        self.assertEqual(
            read_waiting_status(self.root, "research-list")["context"],
            self.given["context"],
        )

    def test_unicode_and_quoted_record_content_roundtrips_without_normalising(self):
        self.given["records"][1]["text"] = (
            "  „Wort“\nmit\u0085Trennung\u2028und\u2029Ende  "
        )
        self.given["records"][1]["assessment"] = "```jsonl\n{}\n```"
        result = self.publish()
        self.assertTrue(result["ok"], result)
        rows, problems = ingest.read_ingestion_file(Path(result["path"]))
        self.assertEqual(problems, [])
        self.assertEqual([record for _, record in rows], self.given["records"])

    def test_traversal_hidden_names_and_multiline_titles_are_rejected(self):
        for name in ("../outside", ".hidden", "/tmp/test", "a/b", "a\\b", "..", ""):
            with self.subTest(name=name):
                result = self.publish({**self.given, "name": name})
                self.assertFalse(result["ok"])
        for title in ("first\nsecond", "first\n", "", " "):
            self.assertFalse(self.publish({**self.given, "title": title})["ok"])
        self.assertFalse((self.root / "waiting").exists())

    def test_existing_note_is_never_replaced_and_changes_conflict(self):
        first = self.publish()
        path = Path(first["path"])
        initial = path.read_bytes()
        retry = self.publish({**self.given, "name": "research-list.md"})
        self.assertTrue(retry["ok"], retry)
        self.assertTrue(retry["existing"])
        self.assertFalse(retry["published"])
        for change in (
            {"title": "Changed"},
            {"context": "Changed"},
            {"records": self.given["records"][:1]},
        ):
            result = self.publish({**self.given, **change})
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "conflict")
            self.assertEqual(path.read_bytes(), initial)

    def test_exact_retry_does_not_need_the_source_or_reverify_entered_evidence(self):
        self.publish()
        unavailable = base.FakeDoor()
        unavailable.call = lambda *args, **kwargs: (_ for _ in ()).throw(
            OSError("offline")
        )
        result = self.publish(door=unavailable)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["existing"])
        self.assertEqual(result["verification"]["state"], "not_performed")

    def test_partial_and_harvested_replay_preserve_all_content(self):
        first = self.publish()
        path = Path(first["path"])
        answer = {"label": "M2", "enter": False, "belege": [], "similar": []}
        drafts = {record["label"]: record for record in self.given["records"]}
        lists.append_answer(lists.answers_path(path), answer, drafts)
        history = self.root / "harvested"
        history.mkdir(exist_ok=True)
        lists.append_answer(
            history / "research-list.answers.20260926.jsonl",
            {"label": "M1", "enter": True, "belege": [1], "similar": []},
            drafts,
        )
        path.write_text(
            path.read_text()
            + lists.entered_line(
                "2026-09-26T00:00:00Z",
                [("M1", "S-99")],
                "research-list.answers.20260926.jsonl",
                "abc",
            )
            + "\n"
        )
        before = base.snapshot(self.root)
        retry = self.publish()
        self.assertEqual(retry["state"], "partly_entered", retry)
        self.assertEqual(
            [draft["state"] for draft in retry["drafts"]], ["entered", "marked"]
        )
        self.assertEqual(base.snapshot(self.root), before)
        lists.append_answer(
            history / "research-list.answers.20260926-2.jsonl",
            {"label": "M2", "enter": True, "belege": [], "similar": []},
            drafts,
        )
        path.write_text(
            path.read_text()
            + lists.entered_line(
                "2026-09-26T00:01:00Z",
                [("M2", "S-100")],
                "research-list.answers.20260926-2.jsonl",
                "abc",
            )
            + "\n"
        )
        ingest.move_to_harvested(
            self.root,
            path,
            ingest.harvested_line(ingest.now(), ["S-100"], "trace", None),
        )
        before = base.snapshot(self.root)
        retry = self.publish()
        self.assertTrue(retry["ok"], retry)
        self.assertEqual(retry["state"], "harvested")
        self.assertIsNone(retry["werkbank_url"])
        self.assertTrue(all(row["werkbank_url"] is None for row in retry["drafts"]))
        self.assertEqual(base.snapshot(self.root), before)
        self.assertFalse(path.exists())

    def test_only_legitimate_trailing_lifecycle_lines_are_ignored(self):
        first = self.publish()
        path = Path(first["path"])
        path.write_text(path.read_text() + "arbitrary changed prose\n")
        result = self.publish()
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "conflict")

    def test_atomic_publication_exposes_complete_note_and_same_name_is_serialized(self):
        import os

        real_link = os.link

        def inspect_link(source, destination):
            self.assertFalse(Path(destination).exists())
            blocks, _ = ingest.jsonl_blocks(Path(source).read_text())
            self.assertEqual(len(blocks), 1)
            self.assertEqual(len(blocks[0]), 2)
            return real_link(source, destination)

        with (
            patch("door.waiting_storage.os.link", side_effect=inspect_link),
            ThreadPoolExecutor(max_workers=4) as executor,
        ):
            results = list(executor.map(lambda _: self.publish(), range(4)))
        self.assertTrue(all(result["ok"] for result in results), results)
        self.assertEqual(sum(result["published"] for result in results), 1)
        self.assertEqual(sum(result["existing"] for result in results), 3)
        self.assertEqual(list((self.root / "waiting").glob("*.tmp")), [])

    def test_concurrent_changed_submissions_preserve_one_whole_payload(self):
        given = [self.given, {**self.given, "title": "A different list"}]
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(self.publish, given))
        self.assertEqual(sum(result["published"] for result in results), 1)
        self.assertEqual(sum(result["state"] == "conflict" for result in results), 1)
        winner = next(result for result in results if result["published"])
        note = waiting.read_note(self.root, Path(winner["path"]))
        self.assertEqual(len(note["records"]), 2)

    def test_redirected_room_and_note_are_refused(self):
        outside = Path(self.temporary.name) / "outside"
        outside.mkdir()
        room = self.root / "waiting"
        room.symlink_to(outside, target_is_directory=True)
        self.assertFalse(self.publish()["ok"])
        self.assertEqual(list(outside.iterdir()), [])
        room.unlink()
        room.mkdir()
        other_note = outside / "list.md"
        other_note.write_text("other content")
        (room / "research-list.md").symlink_to(other_note)
        self.assertFalse(self.publish()["ok"])
        self.assertFalse(read_waiting_status(self.root, "research-list")["ok"])
        self.assertEqual(other_note.read_text(), "other content")

    def test_failed_atomic_publish_never_leaves_partial_visible_note(self):
        with patch("door.waiting_storage.os.link", side_effect=OSError("disk failure")):
            result = self.publish()
        self.assertFalse(result["ok"])
        self.assertFalse((self.root / "waiting" / "research-list.md").exists())
        self.assertEqual(list((self.root / "waiting").glob("*.tmp")), [])

    def test_directory_flush_error_reports_visible_publication_as_completed(self):
        with patch(
            "door.waiting_storage.os.fsync",
            side_effect=[None, OSError("directory flush failed")],
        ):
            result = self.publish()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["published"])
        self.assertFalse(result["durability_confirmed"])
        self.assertIn("durability", " ".join(result["warnings"]))
        self.assertTrue(read_waiting_status(self.root, "research-list")["ok"])
        self.assertTrue(self.publish()["existing"])

    def test_temp_cleanup_error_does_not_turn_publication_into_failure(self):
        with patch(
            "door.waiting_storage.os.unlink", side_effect=OSError("cleanup failed")
        ):
            result = self.publish()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["published"])
        self.assertTrue(Path(result["path"]).is_file())


if __name__ == "__main__":
    unittest.main()
