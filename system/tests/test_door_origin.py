"""The narrow door act that completes ``origin`` on proposed statements."""

from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
from door import origin as origin_module  # noqa: E402
from door import store as store_module  # noqa: E402
from test_door_dolt_write import DatabaseWriteTest, ingestion_line  # noqa: E402


class OriginWriteTest(DatabaseWriteTest):
    def origin(self, rows: list, write: bool = True, json_output: bool = False):
        source = Path(self.where.name) / "origins.jsonl"
        source.write_text(store_module.dump_jsonl(rows), encoding="utf-8")
        args = argparse.Namespace(
            store=self.root,
            file=source,
            write=write,
            json=json_output,
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = origin_module.run(args)
        return code, out.getvalue()

    def new_statement(self, text="Eine neue Aussage für die Herkunft."):
        code, output = self.ingest(
            [ingestion_line(text, "doc_one", fixture_sets.QUOTE_ONE, "Werk Neu")]
        )
        self.assertEqual(code, 0, output)
        return self.statement("S-2")

    def test_dry_run_changes_nothing(self):
        before = self.new_statement()
        log_before = self.log()
        code, output = self.origin(
            [{"id": "S-2", "append": "Frage F1 (Wie hängt das zusammen?)"}],
            write=False,
        )
        self.assertEqual(code, 0, output)
        self.assertIn("DRY RUN", output)
        self.assertEqual(self.statement("S-2"), before)
        self.assertEqual(self.log(), log_before)

    def test_write_appends_origin_and_changes_no_other_statement_field(self):
        before = self.new_statement()
        addition = "Fragen F1, F3 (F1: Erste Frage?; F3: Dritte Frage?)"
        log_before = self.log()
        code, output = self.origin([{"id": "S-2", "append": addition}])
        self.assertEqual(code, 0, output)

        after = self.statement("S-2")
        expected = dict(before)
        expected["origin"] = before["origin"] + "; " + addition
        self.assertEqual(after, expected)
        self.assertEqual(len(self.log()), len(log_before) + 1)
        self.assertEqual(
            self.head(), "origin: 1 proposed statements from origins.jsonl"
        )

    def test_one_non_proposed_statement_refuses_the_whole_file(self):
        self.new_statement()
        before_s1 = self.statement("S-1")
        before_s2 = self.statement("S-2")
        log_before = self.log()
        code, output = self.origin(
            [
                {"id": "S-2", "append": "Frage F1 (Darf geändert werden?)"},
                {"id": "S-1", "append": "Frage F2 (Darf nicht geändert werden?)"},
            ]
        )
        self.assertEqual(code, 1, output)
        self.assertIn("limited to proposed statements", output)
        self.assertEqual(self.statement("S-1"), before_s1)
        self.assertEqual(self.statement("S-2"), before_s2)
        self.assertEqual(self.log(), log_before)

    def test_the_same_suffix_twice_is_a_no_op(self):
        self.new_statement()
        row = {"id": "S-2", "append": "Frage F1 (Einmal genügt.)"}
        code, output = self.origin([row])
        self.assertEqual(code, 0, output)
        after_first, log_after_first = self.statement("S-2"), self.log()

        code, output = self.origin([row])
        self.assertEqual(code, 0, output)
        self.assertIn("Nothing to write", output)
        self.assertEqual(self.statement("S-2"), after_first)
        self.assertEqual(self.log(), log_after_first)

    def test_non_blind_selection_serves_the_completed_origin(self):
        self.new_statement("Eine Aussage, deren Frage im Batch sichtbar ist.")
        addition = "Frage F1 (Welche Frage beantwortet die Aussage?)"
        code, output = self.origin([{"id": "S-2", "append": addition}])
        self.assertEqual(code, 0, output)

        code, output = self.select(
            "origin_visible", ids=["S-2"], limit=1, not_blind=True
        )
        self.assertEqual(code, 0, output)
        task = store_module.read_jsonl(
            self.root / "checks" / "task_origin_visible.jsonl"
        )
        self.assertEqual(len(task), 1)
        self.assertIn(addition, task[0]["provenance"])

    def test_json_result_names_the_act_and_the_commit(self):
        self.new_statement()
        code, output = self.origin(
            [{"id": "S-2", "append": "Frage F1 (JSON?)"}], json_output=True
        )
        self.assertEqual(code, 0, output)
        payload = json.loads(output)
        self.assertEqual(payload["act"], "origin")
        self.assertTrue(payload["written"])
        self.assertEqual(payload["records"][0]["action"], "append")
        self.assertTrue(payload["commit"]["commit_hash"])
