"""The import into the store's database, and reading it back (L6 phase two).

Two halves.  The selection is arithmetic over the files and needs no database,
so it is tested on its own and runs in milliseconds.  The import itself needs
the dolt binary; those tests build one database for the whole class and skip
cleanly where dolt is not installed.

The shared fixtures (fixture_store.py, fixture_sets.py) are used as they are
and never edited: what this needs beyond them — Owner's four receipt files, a
sitting still open, a record whose wording is hard to carry through SQL — is
written into the temporary store by `extend` below.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
import fixture_store  # noqa: E402
from door import apply as apply_module  # noqa: E402
from door import ask, cli, import_files  # noqa: E402
from door import ingest as ingest_module  # noqa: E402
from door import select as select_module  # noqa: E402
from door import store as store_module  # noqa: E402
from door.store import StoreError  # noqa: E402

DOLT_THERE = shutil.which(store_module.DOLT) is not None

# Everything a round trip can lose: umlauts, Owner's guillemets, a line break
# inside a quote, a backslash, an apostrophe, a percent sign.
HARD_TEXT = "Der »Sollwert« kippt — ä, ö, ü, ß — und zwar 100 % sicher."
HARD_QUOTE = (
    "Erste Zeile mit «Zitat».\n"
    "Zweite Zeile mit einem Backslash \\ und einem Apostroph ' und 50 % Anteil.\n"
    "Dritte Zeile."
)


def extend(root: Path) -> Path:
    """What the shared fixture does not carry, written beside it.

    inbox/inbox_H9.jsonl is one of the four home files Owner's fourth rule names,
    so it is where a receipts-only record can be tested at all.  sitting_02 has
    a task file with three records and one ruling: a sitting still open.
    """
    root = Path(root)

    def write(path: Path, rows: list) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(store_module.dump_jsonl(rows), encoding="utf-8")

    receipt = {
        "doc_id": "zot_test",
        "text_start": 100,
        "text_end": 200,
        "quote": HARD_QUOTE,
        "printed_pages": ["419", "420"],
        "work": "Example (2020)",
        "note": "eine Notiz am Beleg",
    }
    write(
        root / "inbox" / "inbox_H9.jsonl",
        [
            {
                "id": "H9-001",
                "text": HARD_TEXT,
                "text_lang": "de",
                "kind": "causal",
                "composition": "atomic",
                "frage": None,
                "belege": [receipt],
                "no_support_found": False,
                "status": "proposed",
                "origin": "Ernte 2026-08-31",
                "confidence": "mittel",
                "confidence_basis": "ein Syntheseschritt",
                "note": "Anker E01 der Quellnotiz.",
                "tier": 1,
                "terms": ["T-2", "T-1"],
            },
            {
                "id": "H9-002",
                "text": "Zweite Aussage mit eigenem Beleg.",
                "kind": "definition",
                "composition": "atomic",
                "belege": [dict(receipt, quote="Ein kurzes Zitat.", note=None)],
                "no_support_found": False,
                "status": "proposed",
                "origin": "Ernte 2026-08-31",
                "merge_candidate": {
                    "target_id": "NIRGENDWO-1",
                    "target_text": "Ein Satz, den dieser Store nicht hat.",
                    "target_file": "inbox/weg.jsonl",
                },
            },
            {
                # One Beleg of the extraction era among two: not receipts-only,
                # so Owner's fourth rule does not take it.
                "id": "H9-003",
                "text": "Aussage mit einem Beleg aus der Extraktionszeit.",
                "kind": "classification",
                "composition": "atomic",
                "belege": [
                    receipt,
                    {
                        "evidence_anchor": "E13",
                        "source": "pending_ingestion/notiz.md",
                        "work": "Kraftfeld",
                        "printed_pages": ["709"],
                    },
                ],
                "no_support_found": False,
                "status": "proposed",
                "origin": "Ernte 2026-08-31",
            },
            {
                "id": "H9-004",
                "text": "Aussage ganz ohne Beleg.",
                "kind": "definition",
                "composition": "atomic",
                "belege": [],
                "no_support_found": True,
                "status": "proposed",
                "origin": "Ernte 2026-08-31",
            },
        ],
    )
    # A sitting still open: three served, one ruled.
    write(
        root / "checks" / "task_sitting_02.jsonl",
        [
            {"id": "S-5", "text": "…"},
            {"id": "X-2", "text": "…"},
            {"id": "H9-004", "text": "…"},
        ],
    )
    write(
        root / "checks" / "rulings_sitting_02.jsonl",
        [
            {
                "id": "S-5",
                "response": "park",
                "note": "Später.",
                "corrected_text": None,
                "relevance_override": "niedrig",
                "ts": "2026-09-01T08:00:00.000000Z",
            }
        ],
    )
    # A closed sitting needs a task file too, or nothing says how many were
    # served: sitting_01 rules two of the two it served.
    write(
        root / "checks" / "task_sitting_01.jsonl",
        [{"id": "X-1", "text": "…"}, {"id": "S-1", "text": "…"}],
    )
    return root


def build_store(where: Path) -> Path:
    root = fixture_store.build(Path(where) / "stores")
    return extend(root)


def door(root: Path, *args) -> tuple[int, str]:
    """Run the command through the door's own command line.

    cli.main turns a StoreError into exit code 1 and a line on stderr, so a
    refusal is read off the code and the message, not off an exception.
    """
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--store", str(root), "import-files", *args])
    return code, out.getvalue() + err.getvalue()


# --- the selection, without a database ---------------------------------------


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = build_store(Path(self.tmp.name))
        self.store = store_module.load_store(self.root, backend="files")
        self.selection = import_files.Selection(self.store, self.root)

    def test_rule_one_takes_every_statement_that_is_not_proposed(self):
        decided = {
            rid for rid, rule in self.selection.rule_of.items() if rule == "decided"
        }
        self.assertEqual(decided, {"S-1", "S-2", "S-3", "S-4"})

    def test_rule_two_takes_the_judged_including_a_skip(self):
        judged = {rid for rid, rule in self.selection.rule_of.items() if rule == "judged"}
        # X-1 was attested in sitting_01, S-5 parked in sitting_02.  S-1 was
        # SKIPPED — seen and not decided — and it is in the selection too,
        # though rule 1 had already taken it for not being proposed.
        self.assertEqual(judged, {"X-1", "S-5"})
        self.assertIn("S-1", self.selection.rule_of)

    def test_a_ruling_on_a_statement_this_store_does_not_have_selects_nothing(self):
        self.assertNotIn("GONE-1", self.selection.rule_of)

    def test_rule_three_takes_everything_served_in_a_sitting_still_open(self):
        served = {
            rid for rid, rule in self.selection.rule_of.items() if rule == "in-progress"
        }
        # S-5 was served AND ruled in the open sitting, X-2 and H9-004 only
        # served; all three are in, because Owner's next keystroke lands on them.
        self.assertEqual(served, {"X-2", "H9-004"})
        self.assertEqual(self.selection.rule_of["S-5"], "judged")

    def test_a_closed_sitting_does_not_make_its_set_in_progress(self):
        by_name = {s["name"]: s for s in self.selection.sittings}
        self.assertFalse(by_name["sitting_01"]["open"])
        self.assertTrue(by_name["sitting_02"]["open"])

    def test_rule_four_takes_receipts_only_records_from_mzs_four_files(self):
        receipts = {
            rid for rid, rule in self.selection.rule_of.items() if rule == "receipts"
        }
        # H9-001 and H9-002 carry nothing but Belegwerk receipts; H9-003 has one
        # Beleg of the extraction era beside them and H9-004 has none at all.
        self.assertEqual(receipts, {"H9-001", "H9-002"})
        self.assertNotIn("H9-003", self.selection.rule_of)

    def test_rule_four_looks_only_at_the_four_files(self):
        # X-1 carries a Belegwerk receipt and is unruled in inbox_X — a file Owner
        # did not name.  It is in the selection only because a sitting judged it.
        self.assertEqual(self.selection.rule_of["X-1"], "judged")

    def test_the_whole_selection_is_the_four_rules_together(self):
        self.assertEqual(
            set(self.selection.ids),
            {"S-1", "S-2", "S-3", "S-4", "S-5", "X-1", "X-2", "H9-001", "H9-002", "H9-004"},
        )

    def test_an_ids_file_overrides_the_whole_selection(self):
        path = Path(self.tmp.name) / "ids.txt"
        path.write_text("# nur diese\nS-3\nX-2\n\n", encoding="utf-8")
        selection = import_files.Selection(self.store, self.root, path)
        self.assertEqual(selection.ids, ["S-3", "X-2"])
        self.assertEqual(set(selection.rule_of.values()), {"given"})
        self.assertIn("--ids-file", selection.source)

    def test_an_ids_file_naming_an_id_this_store_lacks_refuses(self):
        path = Path(self.tmp.name) / "ids.txt"
        path.write_text("S-3\nERFUNDEN-1\n", encoding="utf-8")
        code, text = door(self.root, "--ids-file", str(path))
        self.assertEqual(code, 1)
        self.assertIn("ERFUNDEN-1", text)

    def test_the_attic_splits_by_what_the_belege_are_made_of(self):
        attic = self.selection.attic()
        self.assertEqual([s.id for s in attic["belegwerk_receipts"]], [])
        self.assertEqual([s.id for s in attic["file_anchored"]], ["H9-003"])
        self.assertEqual([s.id for s in attic["no_beleg"]], [])

    def test_every_record_not_selected_lands_in_exactly_one_attic_file(self):
        attic = self.selection.attic()
        landed = [s.id for rows in attic.values() for s in rows]
        self.assertEqual(sorted(landed), sorted(s.id for s in self.selection.not_selected()))
        self.assertEqual(len(landed), len(set(landed)))

    def test_the_dry_run_creates_nothing(self):
        code, text = door(self.root)
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN", text)
        self.assertFalse((self.root / "db").exists())
        self.assertFalse((self.root / "attic" / "not_imported").exists())

    def test_the_dry_run_names_the_merge_proposal_whose_target_is_missing(self):
        missing = self.selection.merge_targets_missing()
        self.assertEqual([row["id"] for row in missing], ["H9-002"])
        self.assertEqual(missing[0]["target_id"], "NIRGENDWO-1")
        self.assertFalse(missing[0]["in_store"])
        _, text = door(self.root)
        self.assertIn("NIRGENDWO-1", text)
        self.assertIn("stored anyway", text)

    def test_the_plan_keeps_every_field_that_has_no_column(self):
        plan = import_files.build_plan(self.root, self.store, self.selection)
        rows = {row["id"]: row for row in plan["statements"]}
        self.assertEqual(rows["H9-001"]["legacy_json"], {"tier": 1})
        self.assertEqual(
            rows["H9-002"]["legacy_json"],
            {"merge_candidate": {"target_file": "inbox/weg.jsonl"}},
        )
        self.assertEqual(rows["H9-002"]["merge_target_id"], "NIRGENDWO-1")
        belege = {row["statement_id"]: row for row in plan["belege"]}
        self.assertEqual(belege["H9-001"]["legacy_json"], {"note": "eine Notiz am Beleg"})
        self.assertIsNone(belege["H9-001"]["verified_ts"])


# --- the import itself -------------------------------------------------------


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class ImportTest(unittest.TestCase):
    """One database, built once, read by every test below."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = build_store(Path(cls.tmp.name))
        cls.files = store_module.load_store(cls.root, backend="files")
        cls.selection = import_files.Selection(cls.files, cls.root)
        cls.code, cls.output = door(cls.root, "--write")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.assertEqual(self.code, 0, self.output)
        self.store = store_module.load_store(self.root)

    def rows(self, query: str) -> list:
        return store_module.dolt_rows(self.root, query)

    def rows_of(self, table: str, columns) -> list:
        """A whole table, every column present even where it is NULL.

        Dolt's JSON output leaves a NULL column out of the row object; giving
        the column list puts it back as None.
        """
        return store_module.dolt_rows(
            self.root,
            "SELECT " + ", ".join(f"`{c}`" for c in columns) + f" FROM `{table}`",
            columns,
        )

    # -- what was written

    def test_the_database_is_where_l6_puts_it(self):
        self.assertTrue((self.root / "db" / ".dolt").is_dir())
        self.assertTrue(store_module.has_database(self.root))

    def test_the_counts_are_the_selection(self):
        counts = {
            table: self.rows(f"SELECT COUNT(*) AS n FROM `{table}`")[0]["n"]
            for table in (
                "statements", "belege", "terms", "statement_terms",
                "rulings", "sittings", "negative_findings",
            )
        }
        self.assertEqual(counts["statements"], len(self.selection.ids))
        self.assertEqual(counts["sittings"], 2)
        self.assertEqual(counts["negative_findings"], 3)
        self.assertEqual(counts["terms"], 3)  # T-1, T-2 and the staged X-T-1

    def test_the_import_is_one_commit_naming_the_act(self):
        log = self.rows("SELECT `message` FROM `dolt_log` ORDER BY `date` DESC")
        self.assertIn("import: phase-1 files", log[0]["message"])
        self.assertIn(f"{len(self.selection.ids)} statements", log[0]["message"])

    def test_no_phase_one_file_is_removed(self):
        for name in ("statements.jsonl", "terms.jsonl", "inbox/inbox_X.jsonl",
                     "inbox/inbox_H9.jsonl", "checks/rulings_sitting_01.jsonl"):
            self.assertTrue((self.root / name).is_file(), name)

    # -- the attic

    def test_the_attic_is_three_files_with_the_home_file_on_every_record(self):
        where = self.root / "attic" / "not_imported"
        self.assertEqual(
            sorted(p.name for p in where.glob("*.jsonl")),
            ["belegwerk_receipts.jsonl", "file_anchored.jsonl", "no_beleg.jsonl"],
        )
        rows = [
            json.loads(line)
            for path in where.glob("*.jsonl")
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertTrue(rows)
        for row in rows:
            self.assertIn("home_file", row)
            self.assertTrue((self.root / row["home_file"]).is_file())
        self.assertEqual(
            {row["id"] for row in rows},
            {s.id for s in self.selection.not_selected()},
        )

    def test_the_attic_record_is_the_record_as_it_stands(self):
        line = (self.root / "attic" / "not_imported" / "file_anchored.jsonl").read_text(
            encoding="utf-8"
        ).splitlines()[0]
        stored = json.loads(line)
        original = dict(self.files.by_id[stored["id"]].record)
        original["home_file"] = stored["home_file"]
        self.assertEqual(stored, original)

    # -- reading it back

    def test_the_backend_selects_itself_by_the_database_being_there(self):
        self.assertEqual(store_module.choose_backend(self.root), "dolt")
        self.assertEqual(store_module.choose_backend(self.root, "files"), "files")
        self.assertEqual(len(self.store.statements), len(self.selection.ids))

    def test_ask_over_the_database_answers_with_the_same_ids_as_over_the_files(self):
        for words in (["Sollwert"], ["Sicherheit"], ["e"]):
            over_files = [
                s.id
                for s in ask.select(self.files, words, show_all=True)
                if s.id in self.selection.rule_of
            ]
            over_database = [s.id for s in ask.select(self.store, words, show_all=True)]
            self.assertEqual(over_files, over_database, words)

    def test_ask_prints_the_same_thing_from_either_backend(self):
        def printed(backend, rid):
            store = store_module.load_store(self.root, backend=backend)
            return "\n".join(ask.render(store, store.by_id[rid], full=True))

        for rid in ("H9-002", "S-1", "X-2"):
            self.assertEqual(printed("dolt", rid), printed("files", rid), rid)

    def test_the_order_of_a_records_term_list_is_not_a_fact_the_store_keeps(self):
        # L6: the term-to-statement links are DERIVED from the statements, and
        # a derived link is a set.  H9-001 lists T-2 before T-1 in the file and
        # comes back sorted; the pair is the same, the sequence is not kept.
        self.assertEqual(
            self.files.by_id["H9-001"].record["terms"], ["T-2", "T-1"]
        )
        self.assertEqual(self.store.by_id["H9-001"].record["terms"], ["T-1", "T-2"])

    def test_the_wording_comes_back_byte_for_byte(self):
        statement = self.store.by_id["H9-001"]
        self.assertEqual(statement.text, HARD_TEXT)
        self.assertEqual(statement.belege[0]["quote"], HARD_QUOTE)
        self.assertIn("\n", statement.belege[0]["quote"])
        self.assertEqual(statement.belege[0]["printed_pages"], ["419", "420"])
        for rid, original in self.files.by_id.items():
            if rid not in self.selection.rule_of:
                continue
            self.assertEqual(self.store.by_id[rid].text, original.text, rid)

    def test_the_record_keeps_the_keys_ask_and_notes_read(self):
        record = self.store.by_id["H9-001"].record
        for key in ("text", "status", "kind", "belege", "terms", "note", "origin"):
            self.assertIn(key, record)
        self.assertEqual(record["note"], "Anker E01 der Quellnotiz.")
        self.assertEqual(record["tier"], 1)  # out of legacy_json, unchanged
        self.assertEqual(sorted(record["terms"]), ["T-1", "T-2"])
        self.assertEqual(record["belege"][0]["note"], "eine Notiz am Beleg")
        merge = self.store.by_id["H9-002"].record["merge_candidate"]
        self.assertEqual(merge["target_id"], "NIRGENDWO-1")
        self.assertEqual(merge["target_file"], "inbox/weg.jsonl")

    def test_the_home_file_survives_as_provenance(self):
        self.assertEqual(self.store.by_id["H9-001"].home, "inbox/inbox_H9.jsonl")
        self.assertEqual(self.store.by_id["S-1"].home, "statements.jsonl")
        self.assertIn("statements.jsonl", self.store.homes)

    def test_the_terms_and_the_negative_findings_come_back(self):
        self.assertEqual(sorted(self.store.terms), ["T-1", "T-2", "X-T-1"])
        self.assertEqual(self.store.terms["X-T-1"]["label"], "Autonomieanspruch")
        self.assertEqual(self.store.terms["X-T-1"]["home"], "inbox/inbox_X_terms.jsonl")
        self.assertEqual(len(self.store.negative_findings), 3)
        self.assertIn("S-4", self.store.negatives_by_statement)

    # -- the rulings

    def test_every_ruling_of_every_sitting_on_a_selected_statement_is_there(self):
        rulings = store_module.load_rulings(self.root)
        self.assertEqual(
            sorted((r["_run"], r["id"]) for r in rulings),
            [("sitting_01", "S-1"), ("sitting_01", "X-1"), ("sitting_02", "S-5")],
        )
        self.assertEqual(
            [r["note"] for r in rulings if r["id"] == "S-5"], ["Später."]
        )
        self.assertEqual(
            [r["relevance_override"] for r in rulings if r["id"] == "S-5"], ["niedrig"]
        )

    def test_a_ruling_whose_statement_is_not_selected_is_reported_not_imported(self):
        self.assertIn("GONE-1", self.output)
        rows = self.rows("SELECT `statement_id` FROM `rulings` WHERE `statement_id` = 'GONE-1'")
        self.assertEqual(rows, [])

    def test_applied_at_comes_from_the_records_the_sitting_reached(self):
        # Nothing in this fixture carries the old `ruling` stamp, so a closed
        # sitting whose verdicts were never applied has no applied_at either —
        # which is the honest answer, not a made-up date.
        sittings = {
            row["name"]: row
            for row in self.rows_of("sittings", store_module.SITTING_COLUMNS)
        }
        self.assertIsNone(sittings["sitting_01"]["applied_at"])
        self.assertEqual(sittings["sitting_01"]["kind"], "sitting")
        self.assertEqual(sittings["sitting_01"]["rulings_file"], "checks/rulings_sitting_01.jsonl")
        self.assertIsNotNone(sittings["sitting_01"]["imported_at"])

    def test_a_sitting_still_in_progress_carries_no_applied_at(self):
        rows = store_module.dolt_rows(
            self.root,
            "SELECT `applied_at` FROM `rulings` WHERE `sitting` = 'sitting_02'",
            ("applied_at",),
        )
        self.assertEqual([row["applied_at"] for row in rows], [None])
        sitting = store_module.dolt_rows(
            self.root,
            "SELECT `applied_at` FROM `sittings` WHERE `name` = 'sitting_02'",
            ("applied_at",),
        )
        self.assertIsNone(sitting[0]["applied_at"])

    def test_applied_at_is_taken_from_the_ruling_stamp_when_there_is_one(self):
        # The tool that predates the door writes ruling:{run,response,ts} onto
        # the records it applied; that stamp IS the record of the apply.
        store = store_module.load_store(self.root, backend="files")
        store.by_id["X-1"].record["ruling"] = {
            "run": "sitting_01",
            "response": "ja",
            "ts": "2026-09-01T09:30:00.000000Z",
        }
        plan = import_files.build_plan(self.root, store, import_files.Selection(store, self.root))
        rulings = {(r["sitting"], r["statement_id"]): r for r in plan["rulings"]}
        self.assertEqual(
            rulings[("sitting_01", "X-1")]["applied_at"], "2026-09-01T09:30:00.000000Z"
        )
        self.assertIsNone(rulings[("sitting_01", "S-1")]["applied_at"])
        self.assertIsNone(rulings[("sitting_02", "S-5")]["applied_at"])
        by_name = {row["name"]: row for row in plan["sittings"]}
        self.assertEqual(by_name["sitting_01"]["applied_at"], "2026-09-01T09:30:00.000000Z")

    # -- the guards

    def test_a_second_write_is_refused(self):
        code, text = door(self.root, "--write")
        self.assertEqual(code, 1)
        self.assertIn("exists already", text)

    def test_the_schema_refuses_a_status_outside_the_vocabulary(self):
        with self.assertRaises(StoreError):
            store_module.dolt_script(
                self.root,
                "INSERT INTO `statements` (`id`, `text`, `status`) "
                "VALUES ('Z-1', 'x', 'erfunden');\n",
            )

    def test_the_schema_refuses_a_second_ruling_on_one_id_in_one_sitting(self):
        with self.assertRaises(StoreError):
            store_module.dolt_script(
                self.root,
                "INSERT INTO `rulings` (`sitting`, `position`, `statement_id`, `response`) "
                "VALUES ('sitting_01', 99, 'X-1', 'ja');\n",
            )

    def test_verify_passes_over_the_store_it_just_wrote(self):
        code, text = door(self.root, "--verify")
        self.assertEqual(code, 0, text)
        self.assertIn("both backends agree", text)
        self.assertNotIn("DIFF", text)

    def test_verify_reports_a_difference_and_exits_one(self):
        store_module.dolt_script(
            self.root,
            "UPDATE `statements` SET `text` = 'etwas anderes' WHERE `id` = 'H9-001';\n",
        )
        try:
            code, text = door(self.root, "--verify")
            self.assertEqual(code, 1)
            self.assertIn("THE BACKENDS DISAGREE", text)
            self.assertIn("texts byte for byte", text)
        finally:
            store_module.dolt_script(
                self.root,
                "UPDATE `statements` SET `text` = "
                + store_module.sql_literal(HARD_TEXT)
                + " WHERE `id` = 'H9-001';\n",
            )


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class SqlLiteralTest(unittest.TestCase):
    """What goes in comes out, character for character."""

    def test_every_awkward_string_survives_the_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "stores"
            (root / "db").mkdir(parents=True)
            (root / "schema.json").write_text(
                json.dumps(fixture_store.SCHEMA, ensure_ascii=False), encoding="utf-8"
            )
            store_module.dolt(
                root,
                ["init", "--name", store_module.DOLT_NAME, "--email", store_module.dolt_email()],
            )
            store_module.dolt_script(root, import_files.schema_sql())
            hard = [
                "einfach",
                "Zeile\nZeile",
                "Tabulator\tund Rücklauf",
                "Backslash \\ und \\n als zwei Zeichen",
                "Apostroph ' und Anführung \" und «Guillemets» und »deutsche«",
                "Prozent %, Unterstrich _, Semikolon ; und -- kein Kommentar",
                "ä ö ü ß Ä Ö Ü — – … „quote“ ‚single'",
            ]
            rows = [
                {
                    "id": f"Z-{number}",
                    "text": text,
                    "status": "proposed",
                    "legacy_json": {"echo": text},
                }
                for number, text in enumerate(hard)
            ]
            store_module.dolt_script(
                root,
                "\n".join(
                    import_files.insert_statements(
                        "statements", ("id", "text", "status", "legacy_json"), rows
                    )
                ),
            )
            back = {
                row["id"]: row
                for row in store_module.dolt_rows(
                    root, "SELECT `id`, `text`, `legacy_json` FROM `statements`"
                )
            }
            for row in rows:
                self.assertEqual(back[row["id"]]["text"], row["text"])
                self.assertEqual(back[row["id"]]["legacy_json"], {"echo": row["text"]})


if __name__ == "__main__":
    unittest.main()


# --- the acts that write records, over a store that has moved --------------


class WriteGuardTest(unittest.TestCase):
    """The phase-1 file write path is not taken when the store is the database.

    Ingest and Apply write the database now; what this class holds is the rule
    that they must not ALSO write the files, and that a store whose database
    cannot be read writes nothing anywhere.  No dolt binary is needed: an empty
    `db/.dolt` marker is what `has_database` looks at, and a marker is not a
    database, so every act over it fails and leaves the files alone.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = build_store(Path(self.tmp.name))
        self.home = self.root / "inbox" / "inbox_X.jsonl"
        self.before = self.home.read_bytes()

    def mark_as_database(self):
        (self.root / "db" / ".dolt").mkdir(parents=True)

    # -- the rule itself

    def test_the_file_backend_may_write(self):
        store_module.require_file_write_backend(self.root, "apply")  # no refusal

    def test_the_database_backend_may_not(self):
        self.mark_as_database()
        with self.assertRaises(StoreError) as caught:
            store_module.require_file_write_backend(self.root, "apply")
        message = str(caught.exception)
        self.assertIn("the store is the database now", message)
        self.assertIn("the phase-1 file write path is not the one to take", message)
        self.assertIn("apply", message)

    def test_a_forced_file_backend_may_write_again(self):
        # AUSSAGEWERK_BACKEND=files says the files ARE the store for this run,
        # and then writing them is coherent.
        self.mark_as_database()
        os.environ["AUSSAGEWERK_BACKEND"] = "files"
        self.addCleanup(os.environ.pop, "AUSSAGEWERK_BACKEND", None)
        store_module.require_file_write_backend(self.root, "apply")

    # -- apply

    def test_apply_write_over_a_database_it_cannot_read_touches_no_file(self):
        # The marker is not a database, so the act cannot get as far as writing
        # anything.  What matters is where it does NOT fall back to: the home
        # file is byte for byte as it was.
        self.mark_as_database()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.root), "apply", "sitting_01", "--write"])
        self.assertEqual(code, 1)
        self.assertIn("dolt", err.getvalue())
        self.assertEqual(self.home.read_bytes(), self.before)

    def test_apply_without_write_fails_the_same_way(self):
        # A dry run reads the store too, and over a marker directory that is a
        # dolt failure — the same one, because both modes read the same store.
        self.mark_as_database()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.root), "apply", "sitting_01"])
        self.assertEqual(code, 1)
        self.assertIn("dolt", err.getvalue())

    # -- ingest

    def test_ingest_write_over_a_database_it_cannot_read_writes_no_file(self):
        self.mark_as_database()
        source = Path(self.tmp.name) / "ingestion.jsonl"
        source.write_text(
            store_module.dump_jsonl(
                [{"text": "Eine neue Aussage.", "kind": "definition", "belege": []}]
            ),
            encoding="utf-8",
        )
        inbox_before = sorted(p.name for p in (self.root / "inbox").glob("*.jsonl"))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(
                ["--store", str(self.root), "ingest", str(source), "--by", "mz", "--write"]
            )
        self.assertEqual(code, 1)
        self.assertIn("dolt", err.getvalue())
        self.assertEqual(
            sorted(p.name for p in (self.root / "inbox").glob("*.jsonl")), inbox_before
        )
        self.assertEqual(self.home.read_bytes(), self.before)


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class DatabaseBackedActsTest(unittest.TestCase):
    """What the three acts read once the store IS the database.

    The store is imported with an --ids-file that deliberately leaves records
    behind in the files: anything the database does not hold must be invisible
    to Apply's lookup, to Select's pool and to Ingest's id counter.  If one of
    them still opened a file, the left-behind records would show up.
    """

    LEFT_BEHIND = ("R-1", "R-2", "K-8", "Q-2", "S-50")

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = fixture_sets.build(Path(cls.tmp.name) / "stores")
        # An id in the files that the import will not take: over the files the
        # next free id is S-51, over the database it is S-2.
        (cls.root / "inbox" / "inbox_S.jsonl").write_text(
            store_module.dump_jsonl(
                [fixture_sets.statement("S-50", "Eine Aussage, die draußen bleibt.")]
            ),
            encoding="utf-8",
        )
        cls.imported = ["S-1", "K-1", "K-2", "K-3", "K-4", "K-5", "K-6", "K-7", "Q-1", "Q-3"]
        ids_file = Path(cls.tmp.name) / "ids.txt"
        ids_file.write_text("\n".join(cls.imported) + "\n", encoding="utf-8")
        cls.files = store_module.load_store(cls.root, backend="files")
        cls.code, cls.output = door(cls.root, "--ids-file", str(ids_file), "--write")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.assertEqual(self.code, 0, self.output)
        self.store = store_module.load_store(self.root)

    def test_the_left_behind_records_are_in_the_files_and_not_in_the_store(self):
        for rid in self.LEFT_BEHIND:
            self.assertIn(rid, self.files.by_id, rid)
            self.assertNotIn(rid, self.store.by_id, rid)

    # -- apply

    def test_apply_looks_a_record_up_through_the_backend(self):
        fixture_sets.write_rulings(
            self.root, "run_db", [{"id": "K-1", "response": "ja"}]
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = apply_module.run(
                argparse.Namespace(
                    store=self.root,
                    rulings_file="run_db",
                    write=False,
                    json=False,
                    accept_normalisation=False,
                )
            )
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("K-1", out.getvalue())
        self.assertIn("DRY RUN", out.getvalue())

    def test_apply_refuses_a_ruling_on_a_record_the_database_does_not_hold(self):
        # R-1 is in inbox/ingest_R.jsonl and was not imported.  If the lookup
        # still read the files it would be found and the ruling would apply.
        fixture_sets.write_rulings(
            self.root, "run_missing", [{"id": "R-1", "response": "ja"}]
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = apply_module.run(
                argparse.Namespace(
                    store=self.root,
                    rulings_file="run_missing",
                    write=False,
                    json=False,
                    accept_normalisation=False,
                )
            )
        self.assertEqual(code, 1)
        self.assertIn("R-1", out.getvalue())
        self.assertIn("no record", out.getvalue())

    def test_apply_write_over_the_database_leaves_the_phase_one_files_alone(self):
        # The write lands in the tables; the JSON Lines files beside them are a
        # copy nobody reads any more, and nothing writes into them.  Done on a
        # copy of the store so the class's other tests read the store as
        # imported.
        where = tempfile.TemporaryDirectory()
        self.addCleanup(where.cleanup)
        root = Path(where.name) / "stores"
        shutil.copytree(self.root, root)
        home = root / "inbox" / "inbox_K.jsonl"
        before = home.read_bytes()
        fixture_sets.write_rulings(root, "run_w", [{"id": "K-1", "response": "ja"}])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(root), "apply", "run_w", "--write"])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertEqual(home.read_bytes(), before)
        self.assertEqual(store_module.load_store(root).by_id["K-1"].status, "attested")

    # -- ingest

    def test_ingest_counts_ids_through_the_backend(self):
        # Over the files S-50 is taken and the next id is S-51; over the
        # database only S-1 is, and the next is S-2.
        self.assertIn("S-50", ingest_module.taken_ids(self.files))
        self.assertNotIn("S-50", ingest_module.taken_ids(self.store))
        self.assertEqual(ingest_module.next_ids(self.files, 1), ["S-51"])
        self.assertEqual(ingest_module.next_ids(self.store, 1), ["S-2"])

    def test_ingest_sees_a_duplicate_only_where_the_store_holds_one(self):
        # find_duplicates reads store.statements, so what counts as already in
        # the store is what the backend answers with.
        self.assertEqual(
            {s.id for s in self.store.statements}, set(self.imported)
        )

    # -- select

    def test_select_may_still_write_its_seam_files_over_the_database(self):
        args = argparse.Namespace(
            store=self.root, run="db_run", topic=None, skipped=False, latest=False,
            file=None, ids=None, status="proposed", limit=3, seed=1,
            not_blind=False, beleg_keys="six", write=True,
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = select_module.run(args, door=fixture_sets.FakeDoor())
        self.assertEqual(code, 0, out.getvalue())
        task = self.root / "checks" / "task_db_run.jsonl"
        self.assertTrue(task.is_file())
        served = [json.loads(line)["id"] for line in task.read_text().splitlines() if line.strip()]
        self.assertTrue(served)
        # The pool is the database's: nothing left behind can be drawn, and
        # K-2 stays out because a sitting already ruled it.
        for rid in served:
            self.assertIn(rid, self.imported)
            self.assertNotIn(rid, self.LEFT_BEHIND)
        self.assertNotIn("K-2", served)

    def test_select_writes_nothing_into_a_home_file(self):
        home = self.root / "inbox" / "inbox_K.jsonl"
        before = home.read_bytes()
        args = argparse.Namespace(
            store=self.root, run="db_run_2", topic=None, skipped=False, latest=False,
            file=None, ids=None, status="proposed", limit=2, seed=7,
            not_blind=False, beleg_keys="six", write=True,
        )
        with redirect_stdout(io.StringIO()):
            select_module.run(args, door=fixture_sets.FakeDoor())
        self.assertEqual(home.read_bytes(), before)
