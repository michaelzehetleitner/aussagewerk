"""Agent handoff through the CLI, using a temporary store and a fake Belegwerk."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

import test_door_ingest as base
from door import cli, waiting
from test_door_lists import draft
from werkbank.server import Werkbank


class WaitingCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = base.build_store(Path(self.tmp.name) / "stores")
        self.original_ids = set(base.load_store(self.root).by_id)
        self.request = Path(self.tmp.name) / "request.json"
        self.payload = {
            "name": "agent-research",
            "title": "Agent research for review",
            "context": "Examine the relation between the two concepts.",
            "records": [draft("draft-1", "The first research result.")],
        }
        self.request.write_text(json.dumps(self.payload), encoding="utf-8")

    def run_cli(self, arguments, stdin=None):
        out = io.StringIO()
        with (
            redirect_stdout(out),
            patch("door.ingest.live_door", return_value=base.FakeDoor()),
            patch("sys.stdin", io.StringIO(stdin or "")),
        ):
            code = cli.main(
                ["--store", str(self.root), "waiting"] + arguments + ["--json"]
            )
        return code, json.loads(out.getvalue())

    def snapshot(self):
        return {
            str(path.relative_to(self.root)): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }

    def test_check_and_submit_preview_write_nothing(self):
        before = self.snapshot()
        for command in ("check", "submit"):
            with self.subTest(command=command):
                code, result = self.run_cli([command, str(self.request)])
                self.assertEqual(code, 0, result)
                self.assertTrue(result["ok"])
                self.assertEqual(self.snapshot(), before)

    def test_standard_input_handoff_is_visible_to_werkbank_and_preserves_records(self):
        code, result = self.run_cli(
            ["submit", "-", "--write"], json.dumps(self.payload)
        )
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertEqual(
            result["werkbank_url"], "http://127.0.0.1:8796/liste/agent-research.md"
        )
        bench = Werkbank(self.root, "http://127.0.0.1:8791", Path("door.py"), self.root)
        visible, others = bench.overview_rows()
        self.assertEqual([item["name"] for item in visible], ["agent-research.md"])
        self.assertEqual(others, 0)
        view = bench.read_list("agent-research.md")
        self.assertEqual(view["drafts"], self.payload["records"])
        self.assertEqual(view["problems"], [])
        read = waiting.read_note(self.root, self.root / "waiting" / "agent-research.md")
        self.assertEqual(read["problems"], [])
        self.assertEqual(read["title"], self.payload["title"])
        self.assertEqual(set(base.load_store(self.root).by_id), self.original_ids)

    def test_status_reports_a_human_mark_and_retries_preserve_it(self):
        code, result = self.run_cli(["submit", str(self.request), "--write"])
        self.assertEqual(code, 0, result)
        bench = Werkbank(self.root, "http://127.0.0.1:8791", Path("door.py"), self.root)
        bench.append_answer(
            "agent-research.md",
            {
                "label": "draft-1",
                "enter": True,
                "belege": [1],
                "similar": [],
                "note": "Checked.",
            },
        )
        before = self.snapshot()
        code, status = self.run_cli(["status", "agent-research"])
        self.assertEqual(code, 0, status)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(status["drafts"][0]["label"], "draft-1")
        code, result = self.run_cli(["submit", str(self.request), "--write"])
        self.assertEqual(code, 0, result)
        self.assertEqual(self.snapshot(), before)
        self.payload["records"][0]["text"] = (
            "A changed statement that was not reviewed."
        )
        self.request.write_text(json.dumps(self.payload), encoding="utf-8")
        code, result = self.run_cli(["submit", str(self.request), "--write"])
        self.assertEqual(code, 1, result)
        self.assertEqual(self.snapshot(), before)

    def test_malformed_json_and_missing_file_return_structured_errors(self):
        for content in (
            '{"name":',
            '{"name":"first","name":"second"}',
            '{"records":NaN}',
        ):
            with self.subTest(content=content):
                code, result = self.run_cli(["submit", "-", "--write"], content)
                self.assertEqual(code, 1)
                self.assertFalse(result["ok"])
                self.assertTrue(result["problems"])
        code, result = self.run_cli(
            ["check", str(self.request.with_name("missing.json"))]
        )
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertFalse((self.root / "waiting").exists())

    def test_update_stdin_previews_then_replaces_without_transferring_answers(self):
        code, result = self.run_cli(["submit", str(self.request), "--write"])
        self.assertEqual(code, 0, result)
        code, status = self.run_cli(["status", "agent-research"])
        update = json.dumps(
            {
                "name": "agent-research",
                "expected_state": status["current_state"],
                "replace": [
                    {
                        "label": "draft-1",
                        "record": draft("draft-2", "The revised research result."),
                    }
                ],
            }
        )
        before = self.snapshot()
        code, preview = self.run_cli(["update", "-"], update)
        self.assertEqual(code, 0, preview)
        self.assertTrue(preview["dry_run"])
        self.assertEqual(self.snapshot(), before)
        code, result = self.run_cli(["update", "-", "--write"], update)
        self.assertEqual(code, 0, result)
        self.assertTrue(result["updated"])
        self.assertFalse(result["dry_run"])
        code, status = self.run_cli(["status", "agent-research"])
        self.assertEqual(code, 0, status)
        self.assertEqual(status["counts"]["open"], 1)
        self.assertEqual(status["drafts"][0]["state"], "replaced")
        self.assertIsNone(status["drafts"][1]["answer"])
        code, stale = self.run_cli(["update", "-", "--write"], update)
        self.assertEqual(code, 1, stale)
        self.assertFalse(stale["updated"])

    def test_unavailable_source_fails_without_publishing(self):
        with patch(
            "door.ingest.open_belegwerk",
            side_effect=base.StoreError("source unavailable"),
        ):
            code, result = self.run_cli(["submit", str(self.request), "--write"])
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertFalse((self.root / "waiting" / "agent-research.md").exists())

    def test_structure_only_never_contacts_the_source(self):
        with patch(
            "door.ingest.open_belegwerk",
            side_effect=AssertionError("unexpected source call"),
        ):
            code, result = self.run_cli(
                ["check", str(self.request), "--structure-only"]
            )
        self.assertEqual(code, 0, result)
        self.assertFalse((self.root / "waiting").exists())

    def test_configured_werkbank_address_is_returned(self):
        code, result = self.run_cli(
            [
                "submit",
                str(self.request),
                "--write",
                "--werkbank-url",
                "http://127.0.0.1:8800",
            ]
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(
            result["werkbank_url"], "http://127.0.0.1:8800/liste/agent-research.md"
        )


if __name__ == "__main__":
    unittest.main()
