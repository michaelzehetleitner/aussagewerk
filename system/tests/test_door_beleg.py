"""The door act that attaches a Beleg to a statement, or detaches one.

Owner asked for the verb on 2026-09-10.  What these tests pin is what the verb
promises: every Beleg is re-verified before it is written, a Beleg already
there is reported and not written twice, one refusal refuses the whole file,
the statement's wording and status are never touched, and the last Beleg does
not go without Owner saying so.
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
from door import beleg as beleg_module  # noqa: E402
from door import store as store_module  # noqa: E402
from test_door_dolt_write import DatabaseWriteTest, VerifyingDoor  # noqa: E402

# The two Belege the fixture documents can carry, and their locators.
BELEG_ONE = fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "Werk Eins")
BELEG_OCR = fixture_sets.beleg("doc_ocr", fixture_sets.QUOTE_OCR, "Werk Zwei")
LOCATOR_ONE = beleg_module.locator_of(BELEG_ONE)
LOCATOR_OCR = beleg_module.locator_of(BELEG_OCR)


class BelegActTest(DatabaseWriteTest):
    # -- the two forms, as the CLI calls them

    def add(self, statement, belege, write=True, json_output=False, door=None):
        source = Path(self.where.name) / "belege.jsonl"
        source.write_text(store_module.dump_jsonl(belege), encoding="utf-8")
        args = argparse.Namespace(
            store=self.root, statement=statement, file=source,
            write=write, json=json_output,
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = beleg_module.run_add(args, door=door or VerifyingDoor())
        return code, out.getvalue()

    def remove(self, statement, locator, write=True, allow_empty=False, json_output=False):
        args = argparse.Namespace(
            store=self.root, statement=statement, locator=locator,
            write=write, allow_empty=allow_empty, json=json_output,
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = beleg_module.run_remove(args)
        return code, out.getvalue()

    # -- the statement these acts work on

    def new_statement(self, belege=None, text="Eine Aussage, die noch Belege bekommt."):
        code, output = self.ingest(
            [
                {
                    "text": text,
                    "text_lang": "de",
                    "kind": "definition",
                    "belege": list(belege if belege is not None else [BELEG_ONE]),
                }
            ]
        )
        self.assertEqual(code, 0, output)
        return "S-2"

    # -- add

    def test_a_dry_run_verifies_and_writes_nothing(self):
        rid = self.new_statement()
        before, log_before = self.belege(rid), self.log()
        code, output = self.add(rid, [BELEG_OCR], write=False)
        self.assertEqual(code, 0, output)
        self.assertIn("DRY RUN", output)
        self.assertIn("attach", output)
        self.assertEqual(self.belege(rid), before)
        self.assertEqual(self.log(), log_before)

    def test_a_fresh_beleg_is_attached_verified_and_committed(self):
        rid = self.new_statement()
        statement_before = self.statement(rid)
        log_before = self.log()

        code, output = self.add(rid, [BELEG_OCR])
        self.assertEqual(code, 0, output)

        belege = self.belege(rid)
        self.assertEqual(len(belege), 2)
        added = belege[1]
        self.assertEqual(added["position"], 1)
        self.assertEqual(added["doc_id"], "doc_ocr")
        self.assertEqual(added["quote"], fixture_sets.QUOTE_OCR)
        self.assertEqual(added["work"], "Werk Zwei")
        # The printed pages and the verification come from the Belegwerk, not
        # from the file: an old locator is never trusted (L4, L5).
        self.assertEqual(added["printed_pages"], ["471"])
        self.assertEqual(added["verified_trace"], "trace-fixture")
        self.assertEqual(added["pdf_sha256"], VerifyingDoor.PDF_SHA)
        self.assertEqual(added["route"], "ocr")
        self.assertEqual(added["badges"], ["ocr"])
        self.assertTrue(added["verified_ts"])

        # The statement itself is untouched, wording and status included.
        self.assertEqual(self.statement(rid), statement_before)
        self.assertEqual(len(self.log()), len(log_before) + 1)
        self.assertIn(f"beleg add: 1 Belege on {rid}", self.head())

    def test_the_belegwerk_is_asked_again_for_every_beleg(self):
        rid = self.new_statement()
        door = VerifyingDoor()
        code, output = self.add(rid, [BELEG_OCR], door=door)
        self.assertEqual(code, 0, output)
        self.assertIn("cite", [tool for tool, _ in door.calls])

    def test_a_beleg_already_on_the_statement_is_reported_and_not_written_twice(self):
        rid = self.new_statement()
        before, log_before = self.belege(rid), self.log()
        code, output = self.add(rid, [BELEG_ONE])
        self.assertEqual(code, 0, output)
        self.assertIn("present", output)
        self.assertIn("Nothing to write", output)
        self.assertEqual(self.belege(rid), before)
        self.assertEqual(self.log(), log_before)

    def test_a_beleg_that_does_not_verify_refuses_the_whole_file(self):
        rid = self.new_statement()
        before, log_before = self.belege(rid), self.log()
        wrong = dict(
            BELEG_OCR,
            text_start=0,
            text_end=20,
            quote="Ein Satz, der an dieser Stelle nicht steht.",
        )
        code, output = self.add(rid, [BELEG_OCR, wrong])
        self.assertEqual(code, 1, output)
        self.assertIn("refused", output)
        self.assertIn("not found in the document", output)
        self.assertIn("refused whole", output)
        self.assertEqual(self.belege(rid), before)
        self.assertEqual(self.log(), log_before)

    def test_a_malformed_beleg_refuses_the_whole_file(self):
        rid = self.new_statement()
        log_before = self.log()
        code, output = self.add(rid, [{"doc_id": "doc_ocr", "text_start": 10}])
        self.assertEqual(code, 1, output)
        self.assertIn("missing", output)
        self.assertEqual(self.log(), log_before)

    def test_an_unknown_statement_id_is_refused(self):
        log_before = self.log()
        code, output = self.add("S-999", [BELEG_OCR])
        self.assertEqual(code, 1, output)
        self.assertIn("no statement in this store", output)
        self.assertEqual(self.log(), log_before)

    def test_the_first_beleg_of_a_statement_clears_no_support_found(self):
        code, output = self.ingest(
            [{"text": "Owner vermutet etwas ohne Beleg.", "text_lang": "de", "belege": []}],
            by="mz",
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(self.statement("S-2")["status"], "conjectured")
        self.assertTrue(store_module.as_bool(self.statement("S-2")["no_support_found"]))

        code, output = self.add("S-2", [BELEG_ONE])
        self.assertEqual(code, 0, output)
        row = self.statement("S-2")
        self.assertFalse(store_module.as_bool(row["no_support_found"]))
        # The status is not the verb's to change: a ruling or Owner's own entry
        # writes one, and nothing else does (L4, L5).
        self.assertEqual(row["status"], "conjectured")
        self.assertEqual(self.belege("S-2")[0]["position"], 0)

    def test_the_json_plan_names_the_act_and_the_commit(self):
        rid = self.new_statement()
        code, output = self.add(rid, [BELEG_OCR], json_output=True)
        self.assertEqual(code, 0, output)
        payload = json.loads(output)
        self.assertEqual(payload["act"], "beleg add")
        self.assertEqual(payload["statement"], rid)
        self.assertTrue(payload["written"])
        self.assertEqual(payload["belege"][0]["action"], "attach")
        self.assertEqual(payload["belege"][0]["locator"], LOCATOR_OCR)
        self.assertTrue(payload["commit"]["commit_hash"])

    # -- remove

    def test_one_of_two_belege_is_detached_and_the_other_stays(self):
        rid = self.new_statement(belege=[BELEG_ONE, BELEG_OCR])
        statement_before, log_before = self.statement(rid), self.log()

        code, output = self.remove(rid, LOCATOR_ONE)
        self.assertEqual(code, 0, output)

        belege = self.belege(rid)
        self.assertEqual(len(belege), 1)
        self.assertEqual(belege[0]["doc_id"], "doc_ocr")
        self.assertEqual(self.statement(rid), statement_before)
        self.assertEqual(len(self.log()), len(log_before) + 1)
        self.assertIn(f"beleg remove: {LOCATOR_ONE} from {rid}", self.head())

    def test_removing_is_a_dry_run_without_write(self):
        rid = self.new_statement(belege=[BELEG_ONE, BELEG_OCR])
        before, log_before = self.belege(rid), self.log()
        code, output = self.remove(rid, LOCATOR_ONE, write=False)
        self.assertEqual(code, 0, output)
        self.assertIn("DRY RUN", output)
        self.assertEqual(self.belege(rid), before)
        self.assertEqual(self.log(), log_before)

    def test_the_last_beleg_does_not_go_without_the_flag(self):
        rid = self.new_statement()
        before, log_before = self.belege(rid), self.log()
        code, output = self.remove(rid, LOCATOR_ONE)
        self.assertEqual(code, 1, output)
        self.assertIn("is the last Beleg", output)
        self.assertIn("--allow-empty", output)
        self.assertEqual(self.belege(rid), before)
        self.assertEqual(self.log(), log_before)

    def test_the_last_beleg_goes_with_the_flag_and_no_support_found_follows(self):
        rid = self.new_statement()
        code, output = self.remove(rid, LOCATOR_ONE, allow_empty=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.belege(rid), [])
        row = self.statement(rid)
        self.assertTrue(store_module.as_bool(row["no_support_found"]))
        self.assertEqual(row["status"], "proposed")
        self.assertIn("conjectured", output)

    def test_a_locator_that_matches_nothing_is_refused_with_the_ones_that_would(self):
        rid = self.new_statement(belege=[BELEG_ONE, BELEG_OCR])
        log_before = self.log()
        code, output = self.remove(rid, "doc_one@0:1")
        self.assertEqual(code, 1, output)
        self.assertIn("carries no Beleg at", output)
        self.assertIn(LOCATOR_ONE, output)
        self.assertIn(LOCATOR_OCR, output)
        self.assertEqual(self.log(), log_before)

    def test_removing_from_an_unknown_statement_is_refused(self):
        log_before = self.log()
        code, output = self.remove("S-999", LOCATOR_ONE)
        self.assertEqual(code, 1, output)
        self.assertIn("no statement in this store", output)
        self.assertEqual(self.log(), log_before)

    def test_a_detached_beleg_is_still_in_the_stores_history(self):
        rid = self.new_statement(belege=[BELEG_ONE, BELEG_OCR])
        code, output = self.remove(rid, LOCATOR_ONE)
        self.assertEqual(code, 0, output)
        # L6: the store is its own history; the row the act took off is read
        # out of it, which is why nothing about this act is a lost record.
        rows = self.rows(
            "SELECT `quote` FROM `dolt_history_belege` WHERE `statement_id` = "
            + store_module.sql_literal(rid),
            ("quote",),
        )
        self.assertIn(fixture_sets.QUOTE_ONE, [row["quote"] for row in rows])

    # -- the locator itself

    def test_the_locator_of_each_shape(self):
        self.assertEqual(
            beleg_module.locator_of(BELEG_ONE),
            f"doc_one@{BELEG_ONE['text_start']}:{BELEG_ONE['text_end']}",
        )
        self.assertEqual(
            beleg_module.locator_of(
                {"doc_id": "d", "table": 2, "row": "Zeile", "column": "Spalte", "value": "x"}
            ),
            "d@table:2:Zeile:Spalte",
        )
        # An extraction-era Beleg is neither shape and has no locator (L6 debt).
        self.assertIsNone(
            beleg_module.locator_of({"evidence_id": "BC01", "source": "evidence/x.md"})
        )
