"""Guarded list revisions with temporary stores and no live source calls."""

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
from door.store import StoreError
from door.waiting_revision import (
    read_list_changes,
    read_list_state,
    revise_waiting_list,
)
from door.waiting_submission import publish_waiting_list


def draft(label, *, evidence=False):
    return {
        "label": label,
        "proposed": "agent_text" if evidence else "mz_question",
        "assessment": "Eine offene Forschungsfrage.",
        "similar": [],
        "text": f"Welcher Zusammenhang gilt für {label}?",
        "belege": [base.beleg()] if evidence else [],
        "origin": "  thread\nunchanged origin  ",
    }


class WaitingRevisionTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = base.build_store(Path(self.temporary.name) / "stores")
        self.records = [draft("M1", evidence=True), draft("M2"), draft("M3")]
        result = publish_waiting_list(
            self.root,
            {
                "name": "research",
                "title": "Forschung",
                "context": "Eine Frage.",
                "records": self.records,
            },
            write=True,
            door=base.FakeDoor(),
        )
        self.assertTrue(result["ok"], result)
        self.path = self.root / "waiting" / "research.md"

    def tearDown(self):
        self.temporary.cleanup()

    def request(self, **operations):
        return {
            "name": "research",
            "expected_state": read_list_state(self.path),
            **operations,
        }

    def revise(self, given=None, *, write=True, door=None, **operations):
        return revise_waiting_list(
            self.root,
            given or self.request(**operations),
            write=write,
            door=base.FakeDoor() if door is None else door,
        )

    def answer(self, label="M1", *, enter=True, note="Bitte nachrecherchieren."):
        answers = lists.answers_path(self.path)
        row = {
            "label": label,
            "enter": enter,
            "belege": [1] if label == "M1" else [],
            "similar": [],
            "note": note,
            "at": "2026-09-26T10:00:00Z",
        }
        with answers.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def enter(self, label="M1", sid="S-1"):
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(
                "\n"
                + lists.entered_line(
                    "2026-09-26T10:00:00Z",
                    [(label, sid)],
                    "research.answers.20260926.jsonl",
                    "none",
                )
                + "\n"
            )

    def test_add_five_replace_evidence_close_and_preserve_original_bytes(self):
        self.answer()
        answers_before = lists.answers_path(self.path).read_bytes()
        note_before = self.path.read_bytes()
        replacement = draft("M1-researched", evidence=True)
        replacement["belege"] = [base.beleg(start=40000, end=40100)]
        given = self.request(
            add=[draft(f"N{index}") for index in range(5)],
            replace=[{"label": "M1", "record": replacement}],
            close=[{"label": "M2", "reason": "Nach Gespräch vorerst geschlossen."}],
        )
        original = copy.deepcopy(given)
        door = base.FakeDoor()
        result = self.revise(given, door=door)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["updated"])
        self.assertTrue(result["durability_confirmed"])
        self.assertEqual(result["verification"]["verified"], 1)
        self.assertEqual(result["check_scope"], "new_records_only")
        self.assertEqual(
            read_list_state(self.path), {"revision": 1, "answers": 1, "entered": 0, "wordings": 0}
        )
        self.assertEqual(
            read_list_changes(self.path),
            {
                "revision": 1,
                "replaced": {"M1": "M1-researched"},
                "closed": {"M2": "Nach Gespräch vorerst geschlossen."},
            },
        )
        before_prefix, before_suffix = note_before.rsplit(b"```\n", 1)
        self.assertTrue(self.path.read_bytes().startswith(before_prefix))
        self.assertTrue(self.path.read_bytes().endswith(before_suffix))
        self.assertEqual(lists.answers_path(self.path).read_bytes(), answers_before)
        rows, problems = ingest.read_ingestion_file(self.path)
        self.assertEqual(problems, [])
        self.assertEqual(
            [r for _, r in rows], self.records + given["add"] + [replacement]
        )
        self.assertEqual(len(waiting.read_note(self.root, self.path)["records"]), 9)
        self.assertEqual(given, original)
        self.assertEqual(
            result["drafts"][-1]["werkbank_url"],
            "http://127.0.0.1:8796/liste/research.md#M1-researched",
        )
        self.assertEqual(
            [args["expected_start"] for tool, args in door.calls if tool == "cite"],
            [40000],
        )

    def test_replacement_does_not_inherit_old_answer(self):
        self.answer()
        result = self.revise(replace=[{"label": "M1", "record": draft("R1")}])
        self.assertTrue(result["ok"], result)
        rows, _ = ingest.read_ingestion_file(self.path)
        answers, problems = lists.read_answers(
            lists.answers_path(self.path), {r["label"]: r for _, r in rows}
        )
        self.assertEqual(problems, [])
        self.assertIn("M1", answers)
        self.assertNotIn("R1", answers)
        self.assertEqual(read_list_changes(self.path)["replaced"], {"M1": "R1"})

    def test_entered_targets_cannot_be_replaced_or_closed(self):
        self.enter()
        before = base.snapshot(self.root)
        for operation in (
            {"replace": [{"label": "M1", "record": draft("R1")}]},
            {"close": [{"label": "M1", "reason": "fertig"}]},
        ):
            with self.subTest(operation=operation):
                result = self.revise(**operation)
                self.assertFalse(result["ok"])
                self.assertIn("already entered", " ".join(result["problems"]))
                self.assertEqual(base.snapshot(self.root), before)

    def test_completed_real_statement_ids_can_support_new_drafts(self):
        self.enter()
        supported = {**draft("N1"), "supports": ["S-1"]}
        derived = {
            **draft("N2"),
            "derived_from": ["S-1", "S-2"],
            "derivation": "Aus beiden Aussagen folgt diese Forschungsfrage.",
        }
        result = self.revise(add=[supported, derived])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "partly_entered")
        self.assertEqual(
            read_list_state(self.path), {"revision": 1, "answers": 0, "entered": 1, "wordings": 0}
        )
        self.assertEqual(lists.entered_labels(self.path), {"M1": "S-1"})

    def test_stale_human_answer_revision_and_entered_footer_refuse(self):
        given = self.request(add=[draft("N1")])
        self.answer()
        before = base.snapshot(self.root)
        result = self.revise(given)
        self.assertEqual(result["state"], "conflict")
        self.assertEqual(result["current_state"]["answers"], 1)
        self.assertEqual(base.snapshot(self.root), before)
        given = self.request(add=[draft("N1")])
        self.enter()
        before = base.snapshot(self.root)
        result = self.revise(given)
        self.assertEqual(result["state"], "conflict")
        self.assertEqual(result["current_state"]["entered"], 1)
        self.assertEqual(base.snapshot(self.root), before)
        given = self.request(add=[draft("N1")])
        result = self.revise(given)
        self.assertTrue(result["ok"], result)
        before = base.snapshot(self.root)
        retry = self.revise(given)
        self.assertEqual(retry["state"], "conflict")
        self.assertEqual(retry["current_state"]["revision"], 1)
        self.assertEqual(base.snapshot(self.root), before)

    def test_answer_arriving_during_source_check_is_not_overwritten(self):
        outer = self

        class ConcurrentAnswerDoor(base.FakeDoor):
            def call(self, tool, **arguments):
                if tool == "cite":
                    outer.answer()
                return super().call(tool, **arguments)

        note_before = self.path.read_bytes()
        result = self.revise(
            add=[draft("N1", evidence=True)], door=ConcurrentAnswerDoor()
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "conflict")
        self.assertEqual(result["current_state"]["answers"], 1)
        self.assertEqual(self.path.read_bytes(), note_before)

    def test_bad_shapes_and_duplicate_targets_or_labels_are_atomic(self):
        cases = [
            {"extra": True, "add": [draft("N1")]},
            {"add": {}},
            {"replace": [None]},
            {"replace": [{"label": [], "record": {}}]},
            {"close": [{"label": "M1", "reason": []}]},
            {"close": [{"label": "M1", "reason": " "}]},
            {"close": [{"label": "M1", "reason": "x", "extra": 1}]},
            {"add": [draft("N1"), {**draft("N2"), "proposed": {}}]},
            {"add": [{**draft("N1"), "similar": [{"id": [], "mark": "near"}]}]},
            {"add": [None]},
            {"add": [{**draft("N1"), "label": []}]},
            {"add": [draft("M1")]},
            {"add": [draft("N1"), draft("N1")]},
            {"replace": [{"label": "M1", "record": draft("M1")}]},
            {"replace": [{"label": "M1", "record": draft("N1")}], "add": [draft("N1")]},
            {
                "replace": [{"label": "M1", "record": draft("R1")}],
                "close": [{"label": "M1", "reason": "x"}],
            },
            {"close": [{"label": "unknown", "reason": "x"}]},
            {},
        ]
        before = base.snapshot(self.root)
        for operation in cases:
            with self.subTest(operation=operation):
                result = self.revise(self.request(**operation))
                self.assertFalse(result["ok"], result)
                self.assertFalse(result["updated"])
                self.assertEqual(base.snapshot(self.root), before)
        for state in (
            {},
            [],
            {"revision": True, "answers": 0, "entered": 0, "wordings": 0},
            {"revision": -1, "answers": 0, "entered": 0, "wordings": 0},
            {"revision": 0, "answers": 0, "entered": 0},  # without the Fassungen count
            {"revision": 0, "answers": 0, "entered": 0, "wordings": -1},
        ):
            result = self.revise(
                {"name": "research", "expected_state": state, "add": [draft("N1")]}
            )
            self.assertFalse(result["ok"], result)
            self.assertEqual(base.snapshot(self.root), before)

    def test_inactive_targets_cannot_be_changed_twice_and_chains_remain_readable(self):
        self.assertTrue(
            self.revise(replace=[{"label": "M1", "record": draft("R1")}])["ok"]
        )
        before = base.snapshot(self.root)
        bad = self.revise(close=[{"label": "M1", "reason": "x"}])
        self.assertFalse(bad["ok"])
        self.assertEqual(base.snapshot(self.root), before)
        self.assertTrue(
            self.revise(replace=[{"label": "R1", "record": draft("R2")}])["ok"]
        )
        self.assertTrue(
            self.revise(close=[{"label": "R2", "reason": "Noch keine Antwort."}])["ok"]
        )
        self.assertEqual(
            read_list_changes(self.path),
            {
                "revision": 3,
                "replaced": {"M1": "R1", "R1": "R2"},
                "closed": {"R2": "Noch keine Antwort."},
            },
        )
        self.assertEqual(self.path.read_text().count("<!-- waiting-list-state "), 1)

    def test_source_failure_refuses_every_operation_without_rechecking_old_evidence(
        self,
    ):
        class OutageDoor(base.FakeDoor):
            def call(self, tool, **arguments):
                raise RuntimeError("offline")

        before = base.snapshot(self.root)
        result = self.revise(
            add=[draft("N1", evidence=True)],
            close=[{"label": "M2", "reason": "x"}],
            door=OutageDoor(),
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["verification"]["state"], "unavailable")
        self.assertEqual(base.snapshot(self.root), before)
        result = self.revise(add=[draft("N1")], door=OutageDoor())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verification"]["supplied"], 0)

    def test_bad_quote_refuses_replacement(self):
        changed = draft("R1", evidence=True)
        changed["belege"][0]["quote"] = "Not the cited passage."
        before = base.snapshot(self.root)
        door = base.FakeDoor(
            {(base.DOC, 30000, 30100): {"found": False, "status": "not_found"}}
        )
        result = self.revise(replace=[{"label": "M1", "record": changed}], door=door)
        self.assertFalse(result["ok"])
        self.assertEqual(result["verification"]["failed"], 1)
        self.assertEqual(base.snapshot(self.root), before)

    def test_dry_run_and_reads_never_write_or_create_locks(self):
        (self.path.parent / ".waiting.lock").unlink()
        before = base.snapshot(self.root)
        self.assertEqual(
            read_list_changes(self.path), {"revision": 0, "replaced": {}, "closed": {}}
        )
        self.assertEqual(
            read_list_state(self.path), {"revision": 0, "answers": 0, "entered": 0, "wordings": 0}
        )
        result = self.revise(add=[draft("N1")], write=False)
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["updated"])
        self.assertEqual(
            result["next_state"], {"revision": 1, "answers": 0, "entered": 0, "wordings": 0}
        )
        self.assertEqual(result["current_state"]["revision"], 0)
        self.assertIsNone(result["drafts"][0]["werkbank_url"])
        self.assertEqual(base.snapshot(self.root), before)

    def test_current_answers_count_physical_nonblank_lines_even_invalid(self):
        lists.answers_path(self.path).write_bytes(b'\n{"bad":1}\n \t\n{"bad":2}\n')
        self.assertEqual(read_list_state(self.path)["answers"], 2)

    def test_metadata_rejects_malformed_duplicate_unknown_cycle_and_noninteger(self):
        original = self.path.read_bytes()
        cases = [
            "<!-- waiting-list-state {bad} -->",
            '<!-- waiting-list-state {"revision":1,"revision":2,"replaced":{},"closed":{}} -->',
            {"revision": True, "replaced": {}, "closed": {}},
            {"revision": 1.0, "replaced": {}, "closed": {}},
            {"revision": 1, "replaced": [], "closed": {}},
            {"revision": 1, "replaced": {"M1": []}, "closed": {}},
            {"revision": 1, "replaced": {"M1": "unknown"}, "closed": {}},
            {"revision": 1, "replaced": {"M1": "M2", "M2": "M1"}, "closed": {}},
            {"revision": 1, "replaced": {"M1": "M3", "M2": "M3"}, "closed": {}},
            {"revision": 1, "replaced": {"M1": "M2"}, "closed": {"M1": "x"}},
            {"revision": 1, "replaced": {}, "closed": {"unknown": "x"}},
            {"revision": 1, "replaced": {}, "closed": {"M1": []}},
            {"revision": 0, "replaced": {}, "closed": {"M1": "x"}},
            {"revision": 1, "replaced": {}, "closed": {}, "extra": 1},
        ]
        for change in cases:
            comment = (
                change
                if isinstance(change, str)
                else "<!-- waiting-list-state " + json.dumps(change) + " -->"
            )
            with self.subTest(change=change):
                self.path.write_bytes(original + comment.encode() + b"\n")
                with self.assertRaises(StoreError):
                    read_list_changes(self.path)
        valid = (
            b'<!-- waiting-list-state {"revision":1,"replaced":{},"closed":{}} -->\n'
        )
        for content in (
            valid + original,
            original + valid + valid,
            original + b"<!-- waiting-list-state\n{}\n-->\n",
        ):
            self.path.write_bytes(content)
            with self.assertRaises(StoreError):
                read_list_changes(self.path)

    def test_reason_cannot_end_comment_or_add_a_fence_or_entered_footer(self):
        reason = "-->\n```jsonl\n{}\n```\nentered 2026-09-26T10:00:00Z · M3 → S-9 · answers x · Dolt commit none\n<!--"
        result = self.revise(close=[{"label": "M2", "reason": reason}])
        self.assertTrue(result["ok"], result)
        self.assertEqual(read_list_changes(self.path)["closed"], {"M2": reason})
        self.assertEqual(lists.entered_labels(self.path), {})
        self.assertEqual(len(ingest.jsonl_blocks(self.path.read_text())[0]), 1)

    def test_original_prose_crlf_and_footer_bytes_survive(self):
        self.enter()
        original = (
            self.path.read_bytes().replace(b"\n", b"\r\n")
            + b"\r\nArbitrary later prose.\r\n"
        )
        self.path.write_bytes(original)
        result = self.revise(add=[draft("N1")])
        self.assertTrue(result["ok"], result)
        updated = self.path.read_bytes()
        before, after = original.rsplit(b"```\r\n", 1)
        self.assertTrue(updated.startswith(before))
        self.assertTrue(updated.endswith(after))
        rows, problems = ingest.read_ingestion_file(self.path)
        self.assertEqual(problems, [])
        self.assertEqual([r for _, r in rows][:3], self.records)

    def test_harvested_missing_traversal_and_symlink_notes_refuse(self):
        before = base.snapshot(self.root)
        for name in ("missing", "../research", ".research", "/research"):
            result = self.revise(
                {
                    "name": name,
                    "expected_state": {"revision": 0, "answers": 0, "entered": 0, "wordings": 0},
                    "add": [draft("N1")],
                }
            )
            self.assertFalse(result["ok"])
            self.assertEqual(base.snapshot(self.root), before)
        request = self.request(add=[draft("N1")])
        target = self.root / "harvested" / self.path.name
        target.parent.mkdir()
        self.path.rename(target)
        before = base.snapshot(self.root)
        result = self.revise(request)
        self.assertFalse(result["ok"])
        self.assertIn("harvested", " ".join(result["problems"]))
        self.assertEqual(base.snapshot(self.root), before)
        target.rename(self.path)
        target.parent.rmdir()
        linked = self.path.with_name("linked.md")
        linked.symlink_to(self.path)
        result = self.revise({**request, "name": "linked"})
        self.assertFalse(result["ok"])

    def test_atomic_replace_failure_leaves_note_and_answers_unchanged(self):
        self.answer()
        before = base.snapshot(self.root)
        with patch(
            "door.waiting_revision.os.replace", side_effect=OSError("injected failure")
        ):
            result = self.revise(add=[draft("N1")])
        self.assertFalse(result["ok"])
        self.assertFalse(result["updated"])
        self.assertEqual(base.snapshot(self.root), before)

    def test_concurrent_revisions_only_one_wins(self):
        first = self.request(add=[draft("N1")])
        second = self.request(add=[draft("N2")])
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.revise, [first, second]))
        self.assertEqual(sum(result["ok"] for result in results), 1, results)
        self.assertEqual(sum(result["state"] == "conflict" for result in results), 1)
        self.assertEqual(read_list_state(self.path)["revision"], 1)
        rows, _ = ingest.read_ingestion_file(self.path)
        self.assertEqual(len(rows), 4)


if __name__ == "__main__":
    unittest.main()
