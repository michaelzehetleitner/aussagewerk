"""The 30/10/5/4 research cycle, through the door and Werkbank view."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

import test_door_ingest as base
from door import cli, ingest, lists, waiting_submission
from door.waiting_revision import revise_waiting_list
from test_door_lists import draft
from werkbank import pages
from werkbank.server import Werkbank


class OpenDrafts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.labels = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "article" and "data-open" in data:
            self.labels.append(data["id"])


class WaitingWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        self.bench = Werkbank(
            self.root, "http://127.0.0.1:8791", Path("door.py"), self.root
        )
        self.payload = {
            "name": "research-cycle",
            "title": "Research cycle",
            "context": "Research these statements, then discuss revisions with the owner.",
            "records": [self.record(f"draft-{n}", n) for n in range(1, 31)],
        }
        result = waiting_submission.publish_waiting_list(
            self.root, self.payload, write=True, door=base.FakeDoor()
        )
        self.assertTrue(result["ok"], result)
        self.path = self.root / "waiting" / "research-cycle.md"

    def record(self, label, number):
        record = draft(label, f"Research statement number {number}.", similar=())
        record["belege"] = [base.beleg(30000 + 200 * number, 30100 + 200 * number)]
        return record

    def mark(self, label, enter=True, note=None, similar=(), belege=None):
        return self.bench.append_answer(
            self.path.name,
            {
                "label": label,
                "enter": enter,
                "belege": ([1] if enter else []) if belege is None else belege,
                "similar": list(similar),
                "note": note,
            },
        )

    def status(self):
        result = waiting_submission.read_waiting_status(self.root, self.path.name)
        self.assertTrue(result["ok"], result)
        return result

    def apply_marks(self, write=True):
        """The dry run, and with write the write given the dry run's list state."""
        command = [
            "--store", str(self.root), "ingest", str(self.path),
            "--answers", "--by", "mz", "--json",
        ]
        dry = self.run_ingest(command)
        if not write:
            return dry
        state = json.dumps(dry["list_state"])
        return self.run_ingest(command + ["--write", "--expected-state", state])

    def run_ingest(self, command):
        args = cli.build_parser().parse_args(command)
        out = io.StringIO()
        with redirect_stdout(out):
            code = ingest.run(args, door=base.FakeDoor())
        self.assertEqual(code, 0, out.getvalue())
        return json.loads(out.getvalue())

    def test_partial_entry_research_notes_revisions_and_final_entry(self):
        for number in range(1, 11):
            self.mark(f"draft-{number}")
        for number in range(11, 15):
            self.mark(
                f"draft-{number}",
                enter=False,
                note=f"Research task {number - 10}: find another source.",
            )
        self.apply_marks()
        status = self.status()
        self.assertEqual(status["counts"]["entered"], 10)
        self.assertEqual(status["counts"]["open"], 20)
        self.assertFalse(lists.answers_path(self.path).exists())
        by_label = {item["label"]: item for item in status["drafts"]}
        for number in range(11, 15):
            self.assertIn(
                "Research task", by_label[f"draft-{number}"]["answer"]["note"]
            )

        supporting_id = by_label["draft-1"]["statement_id"]
        additions = [self.record(f"new-{n}", 100 + n) for n in range(1, 6)]
        additions[0]["supports"] = [supporting_id]
        replacements = [
            {"label": f"draft-{n}", "record": self.record(f"revised-{n}", 200 + n)}
            for n in range(11, 15)
        ]
        request = {
            "name": self.path.name,
            "expected_state": status["current_state"],
            "add": additions,
            "replace": replacements,
        }
        original = self.path.read_bytes()
        preview = revise_waiting_list(self.root, request, door=base.FakeDoor())
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(self.path.read_bytes(), original)
        result = revise_waiting_list(
            self.root, request, write=True, door=base.FakeDoor()
        )
        self.assertTrue(result["ok"], result)
        status = self.status()
        self.assertEqual(status["counts"]["open"], 25)
        self.assertEqual(status["counts"]["entered"], 10)
        self.assertEqual(status["counts"]["replaced"], 4)
        by_label = {item["label"]: item for item in status["drafts"]}
        for number in range(11, 15):
            self.assertIsNone(by_label[f"revised-{number}"]["answer"])
            self.assertIn(
                "Research task", by_label[f"draft-{number}"]["answer"]["note"]
            )

        with patch("door.belege_view.attach_contexts", return_value=None):
            html = pages.render_list(self.bench.list_view(self.path.name))
        visible = OpenDrafts()
        visible.feed(html)
        self.assertEqual(len(visible.labels), 25)
        self.assertNotIn("draft-1", visible.labels)
        self.assertNotIn("draft-11", visible.labels)
        self.assertIn("revised-11", visible.labels)
        self.assertIn("new-1", visible.labels)
        self.assertIn("Verlauf", html)
        with self.assertRaises(base.StoreError):
            self.mark("draft-11")

        stale = revise_waiting_list(
            self.root, request, write=True, door=base.FakeDoor()
        )
        self.assertFalse(stale["ok"], stale)
        for label in visible.labels:
            self.mark(label, similar=[supporting_id] if label == "new-1" else [])
        self.apply_marks()
        status = self.status()
        self.assertEqual(status["state"], "harvested")
        self.assertEqual(status["counts"]["entered"], 35)
        self.assertEqual(status["counts"]["open"], 0)
        self.assertEqual(status["counts"]["replaced"], 4)
        records = [
            json.loads(line)
            for path in (self.root / "inbox").glob("ingest_*.jsonl")
            for line in path.read_text().splitlines()
        ]
        supported = next(r for r in records if r["text"] == additions[0]["text"])
        self.assertIn(
            {"type": "supports", "target": supporting_id}, supported["statement_links"]
        )

    def test_previous_approval_cannot_apply_to_a_replacement(self):
        self.mark("draft-1", note="Approved the original wording.")
        request = {
            "name": self.path.name,
            "expected_state": self.status()["current_state"],
            "replace": [{"label": "draft-1", "record": self.record("revised-1", 400)}],
        }
        result = revise_waiting_list(
            self.root, request, write=True, door=base.FakeDoor()
        )
        self.assertTrue(result["ok"], result)
        plan = self.apply_marks(write=False)
        self.assertEqual(plan["say_so"]["to_enter"], [])
        self.assertIsNone(
            next(d for d in self.status()["drafts"] if d["label"] == "revised-1")[
                "answer"
            ]
        )

    def test_legacy_jsonl_list_still_accepts_its_answers(self):
        legacy = self.path.with_suffix(".jsonl")
        legacy.write_text(
            "\n".join(json.dumps(record) for record in self.payload["records"]) + "\n",
            encoding="utf-8",
        )
        lists.append_answer(
            lists.answers_path(legacy),
            {
                "label": "draft-1",
                "enter": True,
                "belege": [1],
                "similar": [],
                "note": None,
            },
            {record["label"]: record for record in self.payload["records"]},
        )
        self.path = legacy
        result = self.apply_marks(write=False)
        self.assertEqual(result["say_so"]["to_enter"], ["draft-1"])

    def test_proposed_statement_support_is_visible_and_only_selected_links_enter(self):
        additions = [
            draft(
                "support-chosen",
                "A supported conclusion.",
                belege=0,
                similar=(),
                supports=["S-1"],
            ),
            draft(
                "support-unmarked",
                "An unsupported conclusion.",
                belege=0,
                similar=(),
                supports=["S-1"],
            ),
        ]
        result = revise_waiting_list(
            self.root,
            {
                "name": self.path.name,
                "expected_state": self.status()["current_state"],
                "add": additions,
            },
            write=True,
            door=base.FakeDoor(),
        )
        self.assertTrue(result["ok"], result)
        with patch("door.belege_view.attach_contexts", return_value=None):
            view = self.bench.list_view(self.path.name)
            html = "".join(
                pages.render_draft(
                    additions[0], {}, None, view["statements"], view["viewer"]
                )
            )
        self.assertIn(view["statements"]["S-1"]["text"], html)
        self.assertIn('data-id="S-1"', html)
        self.assertNotIn('data-id="S-1" checked', html)
        self.mark("support-chosen", similar=["S-1"], belege=[])
        self.mark("support-unmarked", belege=[])
        self.apply_marks()
        records = [
            json.loads(line)
            for path in (self.root / "inbox").glob("ingest_*.jsonl")
            for line in path.read_text().splitlines()
        ]
        chosen = next(r for r in records if r["text"] == additions[0]["text"])
        unmarked = next(r for r in records if r["text"] == additions[1]["text"])
        self.assertEqual(
            chosen["statement_links"], [{"type": "supports", "target": "S-1"}]
        )
        self.assertEqual(chosen["status"], "attested")
        self.assertEqual(unmarked.get("statement_links", []), [])
        self.assertEqual(unmarked["status"], "conjectured")

    def test_missing_archived_answers_are_reported_instead_of_losing_research_notes(
        self,
    ):
        self.mark("draft-1")
        self.mark("draft-2", enter=False, note="Find a second source.")
        self.apply_marks()
        archive = next((self.root / "harvested").glob("research-cycle.answers.*.jsonl"))
        archive.unlink()
        result = waiting_submission.read_waiting_status(self.root, self.path.name)
        self.assertFalse(result["ok"], result)
        self.assertIn(archive.name, " ".join(result["problems"]))
        args = cli.build_parser().parse_args(
            [
                "--store",
                str(self.root),
                "ingest",
                str(self.path),
                "--answers",
                "--by",
                "mz",
            ]
        )
        say_so = ingest.read_say_so(self.root, self.path, args)
        self.assertIn(archive.name, " ".join(say_so["refusals"]))


if __name__ == "__main__":
    unittest.main()
