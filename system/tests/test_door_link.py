"""The door act that adds a link between two stored statements, or removes one.

Owner asked for the verb on 2026-10-01.  What these tests pin is what the verb
promises: a dry run writes nothing, one act is one commit, a link already there
is reported and not written twice, a second type to the same target and a
derived_from change are refused, a target outside the discussable set is
refused, and neither form touches a wording, a status or a Beleg.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
from door import link as link_module  # noqa: E402
from test_door_dolt_write import DatabaseWriteTest  # noqa: E402

BELEG_ONE = fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "Werk Eins")


class LinkActTest(DatabaseWriteTest):
    # -- the two forms, as the CLI calls them

    def run_form(self, form, statement, link_type, target, write=True, reason=None,
                 json_output=False):
        args = argparse.Namespace(
            store=self.root, statement=statement, type=link_type, target=target,
            reason=reason, write=write, json=json_output,
        )
        out = io.StringIO()
        run = link_module.run_add if form == "add" else link_module.run_remove
        with redirect_stdout(out):
            code = run(args)
        return code, out.getvalue()

    def add(self, *a, **k):
        return self.run_form("add", *a, **k)

    def remove(self, *a, **k):
        return self.run_form("remove", *a, **k)

    def links(self, rid):
        return [(row["type"], row["target_id"]) for row in self.statement_links(rid)]

    def new_statement(self, supports=None, text="Eine Aussage, deren Stützen sich ändern."):
        record = {"text": text, "text_lang": "de", "kind": "definition", "belege": [BELEG_ONE]}
        if supports:
            record["supports"] = list(supports)
        code, output = self.ingest([record])
        self.assertEqual(code, 0, output)
        return "S-2"

    # -- add

    def test_a_dry_run_writes_nothing(self):
        rid = self.new_statement()
        before = self.log()
        code, output = self.add(rid, "supports", "S-1", write=False)
        self.assertEqual(code, 0, output)
        self.assertIn("DRY RUN", output)
        self.assertEqual(self.links(rid), [])
        self.assertEqual(self.log(), before)

    def test_add_writes_one_link_in_one_commit(self):
        rid = self.new_statement()
        before = self.statement(rid)
        log_before = len(self.log())
        code, output = self.add(rid, "supports", "S-1", reason="replaces another support")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.links(rid), [("supports", "S-1")])
        self.assertEqual(len(self.log()), log_before + 1)
        self.assertEqual(self.head(), f"link add: {rid} supports S-1 · replaces another support")
        after = self.statement(rid)
        self.assertEqual(after["text"], before["text"])
        self.assertEqual(after["status"], before["status"])
        self.assertEqual(len(self.belege(rid)), 1)

    def test_a_link_already_there_is_reported_and_not_written_again(self):
        rid = self.new_statement(supports=["S-1"])
        log_before = self.log()
        code, output = self.add(rid, "supports", "S-1")
        self.assertEqual(code, 0, output)
        self.assertIn("present", output)
        self.assertEqual(self.links(rid), [("supports", "S-1")])
        self.assertEqual(self.log(), log_before)

    def test_a_second_type_to_the_same_target_is_refused(self):
        rid = self.new_statement(supports=["S-1"])
        code, output = self.add(rid, "contradicts", "S-1")
        self.assertEqual(code, 1, output)
        self.assertIn("already as supports", output)
        self.assertEqual(self.links(rid), [("supports", "S-1")])

    def test_a_target_out_of_the_discussable_set_is_refused(self):
        rid = self.new_statement()
        code, output = self.add(rid, "supports", "K-8")  # parked in the fixture
        self.assertEqual(code, 1, output)
        self.assertIn("discussable", output)
        self.assertEqual(self.links(rid), [])

    def test_unknown_target_self_link_and_derived_from_are_refused(self):
        rid = self.new_statement()
        for link_type, target, words in (
            ("supports", "S-999", "no statement"),
            ("supports", rid, "itself"),
            ("derived_from", "S-1", "derived_from is not changed"),
            ("explains", "S-1", "no link type"),
        ):
            code, output = self.add(rid, link_type, target)
            self.assertEqual(code, 1, output)
            self.assertIn(words, output)
        self.assertEqual(self.links(rid), [])

    # -- remove

    def test_remove_takes_the_one_link_away_in_one_commit(self):
        rid = self.new_statement(supports=["S-1"])
        log_before = len(self.log())
        code, output = self.remove(rid, "supports", "S-1", write=False)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.links(rid), [("supports", "S-1")])
        code, output = self.remove(rid, "supports", "S-1")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.links(rid), [])
        self.assertEqual(len(self.log()), log_before + 1)
        self.assertEqual(self.head(), f"link remove: {rid} supports S-1")

    def test_removing_a_link_that_is_not_there_names_what_is(self):
        rid = self.new_statement(supports=["S-1"])
        code, output = self.remove(rid, "supports", "K-1")
        self.assertEqual(code, 1, output)
        self.assertIn("carries no supports link to K-1", output)
        self.assertIn("supports S-1", output)

    def test_replacing_a_support_keeps_positions_and_json_reports_the_plan(self):
        rid = self.new_statement(supports=["S-1"])
        self.assertEqual(self.remove(rid, "supports", "S-1")[0], 0)
        code, output = self.add(rid, "supports", "K-1", write=False, json_output=True)
        self.assertEqual(code, 0, output)
        plan = json.loads(output)
        self.assertEqual(plan["action"], "add")
        self.assertEqual(plan["position"], 0)
        self.assertEqual(self.add(rid, "supports", "K-1")[0], 0)
        self.assertEqual(self.links(rid), [("supports", "K-1")])
