"""The three acts writing the store's database (L6 phase two, write side).

Every act of the door is one commit with the act as its message, and an act
is one transaction: it lands whole or not at all.  These tests are that
sentence, checked.

One database is imported once for the whole file and copied for every test
that writes into it, so an act's effect is read in isolation and the tests do
not depend on the order they run in.  They skip cleanly where the dolt binary
is not installed.
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
from door import apply as apply_module  # noqa: E402
from door import cli, import_files  # noqa: E402
from door import ingest as ingest_module  # noqa: E402
from door import select as select_module  # noqa: E402
from door import store as store_module  # noqa: E402

DOLT_THERE = shutil.which(store_module.DOLT) is not None

# Every id fixture_sets writes.  Given as an --ids-file so the whole fixture
# moves into the database: the import's four selection rules are tested next
# door, and what these tests need is a store that holds all of it.
ALL_IDS = (
    ["S-1"]
    + [f"K-{n}" for n in range(1, 9)]
    + ["Q-1", "Q-2", "Q-3", "R-1", "R-2"]
)

# What a round trip through a SQL literal must not touch.  A paragraph break,
# a tab, a backslash, an apostrophe, Owner's guillemets, umlauts, a percent sign.
HARD_TEXT = (
    "Erste Zeile mit «Zitat» und einem Apostroph '.\n\n"
    "Nach einem Absatz: ein Backslash \\ und ein Tabulator\thier, "
    "ä ö ü ß, 100 % — fertig."
)


class VerifyingDoor(fixture_sets.FakeDoor):
    """The stand-in Belegwerk, plus what Ingest writes onto a Beleg.

    The real cite() answers with a `source` block and a citation; the shared
    fixture does not need them and Ingest does, so they are added here rather
    than changed there.
    """

    PDF_SHA = "a" * 64

    def call(self, tool: str, **args):
        answer = super().call(tool, **args)
        if tool == "cite":
            answer = dict(answer)
            answer["source"] = {
                "pdf_sha256": self.PDF_SHA,
                "route": self.docs[args["doc_id"]]["route"],
            }
            answer["citation"] = f"Fixture ({args['doc_id']})"
        return answer


def ingestion_line(text: str, doc: str, quote: str, work: str, **extra) -> dict:
    record = {
        "text": text,
        "text_lang": "de",
        "kind": "definition",
        "belege": [fixture_sets.beleg(doc, quote, work)],
    }
    record.update(extra)
    return record


def write_ingestion(path: Path, rows: list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(store_module.dump_jsonl(rows), encoding="utf-8")
    return path


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class DatabaseWriteTest(unittest.TestCase):
    """One imported database, copied fresh for each test that writes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        master = fixture_sets.build(Path(cls.tmp.name) / "master")
        ids_file = Path(cls.tmp.name) / "ids.txt"
        ids_file.write_text("\n".join(ALL_IDS) + "\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(
                ["--store", str(master), "import-files", "--ids-file", str(ids_file), "--write"]
            )
        assert code == 0, out.getvalue() + err.getvalue()
        cls.master = master

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.where = tempfile.TemporaryDirectory()
        self.addCleanup(self.where.cleanup)
        self.root = Path(self.where.name) / "stores"
        shutil.copytree(self.master, self.root)

    # -- small helpers

    def rows(self, query: str, columns=None) -> list:
        return store_module.dolt_rows(self.root, query, columns)

    def statement(self, rid: str) -> dict:
        found = self.rows(
            "SELECT " + ", ".join(f"`{c}`" for c in store_module.STATEMENT_COLUMNS)
            + f" FROM `statements` WHERE `id` = {store_module.sql_literal(rid)}",
            store_module.STATEMENT_COLUMNS,
        )
        self.assertEqual(len(found), 1, rid)
        return found[0]

    def belege(self, rid: str) -> list:
        return self.rows(
            "SELECT " + ", ".join(f"`{c}`" for c in store_module.BELEG_COLUMNS)
            + f" FROM `belege` WHERE `statement_id` = {store_module.sql_literal(rid)} "
            "ORDER BY `position`",
            store_module.BELEG_COLUMNS,
        )

    def rulings_of(self, sitting: str) -> list:
        return self.rows(
            "SELECT " + ", ".join(f"`{c}`" for c in store_module.RULING_COLUMNS)
            + f" FROM `rulings` WHERE `sitting` = {store_module.sql_literal(sitting)} "
            "ORDER BY `position`",
            store_module.RULING_COLUMNS,
        )

    def sitting(self, name: str) -> list:
        return self.rows(
            "SELECT " + ", ".join(f"`{c}`" for c in store_module.SITTING_COLUMNS)
            + f" FROM `sittings` WHERE `name` = {store_module.sql_literal(name)}",
            store_module.SITTING_COLUMNS,
        )

    def statement_links(self, rid: str) -> list:
        return self.rows(
            "SELECT " + ", ".join(f"`{c}`" for c in store_module.STATEMENT_LINK_COLUMNS)
            + f" FROM `statement_links` WHERE `statement_id` = {store_module.sql_literal(rid)} "
            "ORDER BY `position`",
            store_module.STATEMENT_LINK_COLUMNS,
        )

    def counts(self) -> dict:
        return {
            table: self.rows(f"SELECT COUNT(*) AS `n` FROM `{table}`", ("n",))[0]["n"]
            for table in (
                "statements",
                "belege",
                "statement_terms",
                "statement_links",
                "rulings",
                "sittings",
            )
        }

    def log(self) -> list:
        return self.rows(
            "SELECT `commit_hash`, `message` FROM `dolt_log`", ("commit_hash", "message")
        )

    def head(self) -> str:
        return store_module.dolt_head(self.root).get("message") or ""

    def ingest(self, rows: list, by: str = "agent", label: str = "probe", write: bool = True):
        source = write_ingestion(Path(self.where.name) / f"{label}.jsonl", rows)
        args = argparse.Namespace(
            store=self.root, file=source, by=by, label=label, write=write, json=False
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = ingest_module.run(args, door=VerifyingDoor())
        return code, out.getvalue()

    def apply(self, run: str, rulings: list, write: bool = True):
        fixture_sets.write_rulings(self.root, run, rulings)
        return self.apply_again(run, write=write)

    def apply_again(self, run: str, write: bool = True):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = apply_module.run(
                argparse.Namespace(
                    store=self.root,
                    rulings_file=run,
                    write=write,
                    json=False,
                    accept_normalisation=False,
                )
            )
        return code, out.getvalue() + err.getvalue()

    def select(self, run, **over):
        args = argparse.Namespace(
            store=self.root, run=run, calibration=False, topic=None, skipped=False,
            latest=False, file=None, ids=None, status="proposed", limit=3, seed=1,
            not_blind=False, beleg_keys="six", write=True,
        )
        for key, value in over.items():
            setattr(args, key, value)
        out = io.StringIO()
        with redirect_stdout(out):
            code = select_module.run(args, door=VerifyingDoor())
        return code, out.getvalue()


# --- Ingest ------------------------------------------------------------------


class IngestWriteTest(DatabaseWriteTest):
    def test_an_agents_ingestion_writes_the_statement_its_beleg_and_one_commit(self):
        before = len(self.log())
        code, text = self.ingest(
            [
                ingestion_line(
                    "Eine ganz neue Aussage über Sicherheit.",
                    "doc_one",
                    fixture_sets.QUOTE_ONE,
                    "Werk Neu",
                    terms=["T-1"],
                    origin="Ernte im Faden",
                )
            ]
        )
        self.assertEqual(code, 0, text)

        row = self.statement("S-2")
        self.assertEqual(row["text"], "Eine ganz neue Aussage über Sicherheit.")
        self.assertEqual(row["status"], "proposed")
        self.assertEqual(row["composition"], "atomic")
        self.assertEqual(row["entered_by"], "agent")
        self.assertEqual(row["home_file"], "door")
        self.assertIsNone(row["confidence"])
        self.assertTrue(row["entered_at"])
        self.assertIn("door ingest", row["origin"])
        self.assertIn("Ernte im Faden", row["origin"])
        self.assertIsNone(row["legacy_json"])

        belege = self.belege("S-2")
        self.assertEqual(len(belege), 1)
        self.assertEqual(belege[0]["quote"], fixture_sets.QUOTE_ONE)
        self.assertEqual(belege[0]["doc_id"], "doc_one")
        self.assertEqual(belege[0]["printed_pages"], ["419"])
        self.assertEqual(belege[0]["verified_trace"], "trace-fixture")
        self.assertEqual(belege[0]["pdf_sha256"], VerifyingDoor.PDF_SHA)
        self.assertEqual(belege[0]["route"], "native")
        self.assertTrue(belege[0]["verified_ts"])

        self.assertEqual(
            self.rows(
                "SELECT `term_id` FROM `statement_terms` WHERE `statement_id` = 'S-2'",
                ("term_id",),
            ),
            [{"term_id": "T-1"}],
        )

        log = self.log()
        self.assertEqual(len(log), before + 1)
        self.assertEqual(
            log[0]["message"],
            "ingest: 1 statements by agent from probe.jsonl · trace trace-fixture",
        )

    def test_ask_sees_the_new_statement_at_once(self):
        code, text = self.ingest(
            [
                ingestion_line(
                    "Eine ganz neue Aussage über Wachsamkeit.",
                    "doc_one",
                    fixture_sets.QUOTE_ONE,
                    "Werk Neu",
                )
            ]
        )
        self.assertEqual(code, 0, text)
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--store", str(self.root), "ask", "Wachsamkeit"])
        self.assertEqual(code, 0)
        self.assertIn("S-2", out.getvalue())
        self.assertIn("Wachsamkeit", out.getvalue())

    def test_the_wording_survives_the_round_trip_byte_for_byte(self):
        code, text = self.ingest(
            [ingestion_line(HARD_TEXT, "doc_one", fixture_sets.QUOTE_ONE, "Werk Hart")]
        )
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement("S-2")["text"], HARD_TEXT)
        # And through the reader the other commands use, not only through SQL.
        self.assertEqual(store_module.load_store(self.root).by_id["S-2"].text, HARD_TEXT)

    def test_the_same_file_twice_is_a_same_span_re_read_and_writes_nothing(self):
        rows = [
            ingestion_line(
                "Eine ganz neue Aussage über Sicherheit.",
                "doc_one",
                fixture_sets.QUOTE_ONE,
                "Werk Neu",
            )
        ]
        code, text = self.ingest(rows, label="erst")
        self.assertEqual(code, 0, text)
        before, log_before = self.counts(), self.log()

        code, text = self.ingest(rows, label="zweit")
        self.assertEqual(code, 0, text)
        self.assertIn("same-span re-read", text)
        self.assertIn("nothing to write", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)

    def test_mzs_own_entry_is_attested_and_carries_its_ruling_row(self):
        code, text = self.ingest(
            [
                ingestion_line(
                    "Eine Aussage, die Owner selbst einträgt.",
                    "doc_one",
                    fixture_sets.QUOTE_ONE,
                    "Werk Owner",
                )
            ],
            by="mz",
        )
        self.assertEqual(code, 0, text)
        row = self.statement("S-2")
        self.assertEqual(row["status"], "attested")
        self.assertEqual(row["entered_by"], "mz")

        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        rulings = self.rulings_of(sitting)
        self.assertEqual(len(rulings), 1)
        self.assertEqual(rulings[0]["statement_id"], "S-2")
        self.assertEqual(rulings[0]["response"], "ja")
        self.assertEqual(rulings[0]["position"], 1)
        self.assertTrue(rulings[0]["applied_at"])

        registered = self.sitting(sitting)
        self.assertEqual(len(registered), 1)
        self.assertEqual(registered[0]["kind"], "door")
        self.assertTrue(registered[0]["applied_at"])
        self.assertIn("· trace trace-fixture", self.head())
        self.assertIn("by mz", self.head())

    def test_a_second_entry_of_mzs_on_the_same_day_continues_the_same_sitting(self):
        for number, label in ((1, "erst"), (2, "zweit")):
            code, text = self.ingest(
                [
                    ingestion_line(
                        f"Owner-Aussage Nummer {number}.",
                        "doc_one",
                        fixture_sets.QUOTE_ONE,
                        f"Werk {number}",
                    )
                ],
                by="mz",
                label=label,
            )
            self.assertEqual(code, 0, text)
        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        rulings = self.rulings_of(sitting)
        self.assertEqual([r["position"] for r in rulings], [1, 2])
        self.assertEqual([r["statement_id"] for r in rulings], ["S-2", "S-3"])

    def test_a_conjecture_of_mzs_has_no_beleg_and_no_ruling_row(self):
        source = write_ingestion(
            Path(self.where.name) / "vermutung.jsonl",
            [{"text": "Owner vermutet etwas, wofür es keinen Beleg gibt.", "belege": []}],
        )
        args = argparse.Namespace(
            store=self.root, file=source, by="mz", label="vermutung", write=True, json=False
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = ingest_module.run(args, door=VerifyingDoor())
        self.assertEqual(code, 0, out.getvalue())

        row = self.statement("S-2")
        self.assertEqual(row["status"], "conjectured")
        self.assertEqual(store_module.as_bool(row["no_support_found"]), True)
        self.assertEqual(self.belege("S-2"), [])
        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        self.assertEqual(self.rulings_of(sitting), [])
        self.assertEqual(self.sitting(sitting), [])
        self.assertIn("· trace none", self.head())

    def test_one_refused_record_writes_nothing_at_all(self):
        before, log_before = self.counts(), self.log()
        code, text = self.ingest(
            [
                ingestion_line(
                    "Diese Aussage wäre in Ordnung.",
                    "doc_one",
                    fixture_sets.QUOTE_ONE,
                    "Werk gut",
                ),
                # A quote that is not the document's bytes at those offsets:
                # cite reports exact=false and the whole file stops.
                {
                    "text": "Diese Aussage nicht.",
                    "belege": [
                        dict(
                            fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "Werk schlecht"),
                            quote="Ein Satz, der so nicht im Dokument steht.",
                        )
                    ],
                },
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("nothing was written", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)

    def test_a_dry_run_over_the_database_writes_nothing(self):
        before, log_before = self.counts(), self.log()
        code, text = self.ingest(
            [
                ingestion_line(
                    "Ein Probelauf.", "doc_one", fixture_sets.QUOTE_ONE, "Werk Probe"
                )
            ],
            write=False,
        )
        self.assertEqual(code, 0, text)
        self.assertIn("dry run", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)

    def test_the_next_id_is_counted_through_the_database(self):
        code, _ = self.ingest(
            [
                ingestion_line(
                    "Erste neue Aussage.", "doc_one", fixture_sets.QUOTE_ONE, "Werk 1"
                )
            ],
            label="erst",
        )
        self.assertEqual(code, 0)
        code, _ = self.ingest(
            [
                ingestion_line(
                    "Zweite neue Aussage.", "doc_one", fixture_sets.QUOTE_ONE, "Werk 2"
                )
            ],
            label="zweit",
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.statement("S-3")["text"], "Zweite neue Aussage.")


# --- Apply -------------------------------------------------------------------

EVERY_RESPONSE = [
    {"id": "K-1", "response": "ja", "note": "Gut so."},
    {
        "id": "K-4",
        "response": "korrigieren",
        "corrected_text": "Erster Satz der Korrektur.\nZweiter Satz der Korrektur.",
        "note": "Zwei Aussagen, ein Beleg.",
    },
    {"id": "K-5", "response": "fehler_a"},
    {"id": "K-6", "response": "fehler_b"},
    {"id": "K-7", "response": "park", "relevance_override": "niedrig"},
    {"id": "Q-1", "response": "skip", "note": "Mehr Kontext, bitte."},
]

# Owner's seventh response and the reason it carries (2026-09-10): a rejection
# that asserts no error, a park with a reason, and a ja with none.
VERWERFEN_SITTING = [
    {
        "id": "K-1",
        "response": "verwerfen",
        "grund": "Von einer besseren Aussage abgelöst.",
    },
    {"id": "K-2", "response": "park", "grund": "Nur ein Beispiel."},
    {"id": "K-3", "response": "ja"},
]


class StatementAuthorTest(DatabaseWriteTest):
    """Who wrote the sentence: the column, its defaults, and the migration."""

    def test_an_agents_ingestion_writes_llm_and_mzs_own_entry_writes_mz(self):
        code, text = self.ingest(
            [ingestion_line("Vom Modell.", "doc_one", fixture_sets.QUOTE_ONE, "Werk")]
        )
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement("S-2")["statement_author"], "llm")
        code, text = self.ingest(
            [ingestion_line("Vom Eigentümer.", "doc_one", fixture_sets.QUOTE_ONE, "Werk")],
            by="mz",
        )
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement("S-3")["statement_author"], "mz")

    def test_the_column_refuses_a_value_outside_its_vocabulary(self):
        with self.assertRaises(Exception):
            store_module.dolt_script(
                self.root,
                "UPDATE `statements` SET `statement_author` = 'claude' WHERE `id` = 'S-1';\n",
            )

    def test_a_database_made_before_the_column_gets_it_as_its_own_commit(self):
        store_module.dolt_script(
            self.root,
            "ALTER TABLE `statements` DROP CONSTRAINT `statements_statement_author_vocab`;\n"
            "ALTER TABLE `statements` DROP COLUMN `statement_author`;\n",
        )
        store_module.dolt(self.root, ["add", "-A"])
        store_module.dolt(self.root, ["commit", "-m", "test: without statement_author"])
        have = store_module.columns_in_information_schema(self.root, "statements")
        self.assertNotIn("statement_author", have)

        code, text = self.ingest(
            [ingestion_line("Nach der Migration.", "doc_one", fixture_sets.QUOTE_ONE, "Werk")]
        )
        self.assertEqual(code, 0, text)
        have = store_module.columns_in_information_schema(self.root, "statements")
        self.assertIn("statement_author", have)
        self.assertIn("schema: statements.statement_author added", text)
        messages = [
            row["message"]
            for row in self.rows("SELECT `message` FROM `dolt_log`", ("message",))
        ]
        self.assertIn(store_module.STATEMENT_COLUMNS_COMMIT, messages)
        self.assertTrue(messages[0].startswith("ingest: 1 statements"))
        self.assertEqual(store_module.ensure_statement_columns(self.root), [])
        self.assertEqual(self.statement("S-2")["statement_author"], "llm")

    def test_a_database_with_the_two_value_check_gets_the_third_value(self):
        store_module.dolt_script(
            self.root,
            store_module.STATEMENT_AUTHOR_DROP_CHECK
            + "ALTER TABLE `statements` ADD CONSTRAINT `statements_statement_author_vocab` "
            "CHECK (`statement_author` IS NULL OR `statement_author` IN ('mz', 'llm'));\n",
        )
        store_module.dolt(self.root, ["add", "-A"])
        store_module.dolt(self.root, ["commit", "-m", "test: two-value check"])
        self.assertNotIn("mz+llm", store_module.create_table_ddl(self.root, "statements"))

        code, text = self.ingest(
            [
                ingestion_line(
                    "Gemeinsam.", "doc_one", fixture_sets.QUOTE_ONE, "Werk", statement_author="mz+llm"
                )
            ]
        )
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement("S-2")["statement_author"], "mz+llm")
        self.assertIn("mz+llm", store_module.create_table_ddl(self.root, "statements"))
        messages = [
            row["message"]
            for row in self.rows("SELECT `message` FROM `dolt_log`", ("message",))
        ]
        self.assertIn(store_module.STATEMENT_AUTHOR_VOCAB_COMMIT, messages)
        self.assertEqual(store_module.ensure_statement_columns(self.root), [])


class StatusProposedTest(DatabaseWriteTest):
    """`--by mz --status proposed`: Owner's hand, proposed, no ruling row."""

    def test_mzs_entry_held_for_his_ruling_is_proposed_under_his_hand(self):
        source = write_ingestion(
            Path(self.where.name) / "halten.jsonl",
            [ingestion_line("Owner hält diesen Satz zur Prüfung zurück.", "doc_one",
                            fixture_sets.QUOTE_ONE, "Werk Owner")],
        )
        args = argparse.Namespace(
            store=self.root, file=source, by="mz", status="proposed", label="halten",
            write=True, json=False,
        )
        before = len(self.log())
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ingest_module.run(args, door=VerifyingDoor())
        self.assertEqual(code, 0, out.getvalue())
        row = self.statement("S-2")
        self.assertEqual(row["status"], "proposed")
        self.assertEqual(row["entered_by"], "mz")
        self.assertEqual(row["statement_author"], "mz")
        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        self.assertEqual(self.rulings_of(sitting), [])
        log = self.log()
        self.assertEqual(len(log), before + 1)
        self.assertEqual(
            log[0]["message"],
            "ingest: 1 statements by mz, status proposed, from halten.jsonl · trace trace-fixture",
        )

    def test_enter_records_is_one_act_one_commit_and_the_backup_after_it(self):
        records = [ingestion_line("Eine Aussage über die Werkbank.", "doc_one",
                                  fixture_sets.QUOTE_ONE, "Werk W")]
        before = len(self.log())
        err = io.StringIO()
        with redirect_stderr(err):
            dry = ingest_module.enter_records(
                self.root, records, by="mz", source_name="werkbank-neu", door=VerifyingDoor()
            )
            self.assertEqual(len(self.log()), before)
            result = ingest_module.enter_records(
                self.root, records, by="mz", source_name="werkbank-neu",
                door=VerifyingDoor(), write=True, expected=dry["planned"],
            )
        self.assertTrue(result["written"], result)
        self.assertEqual(result["records"][0]["id"], "S-2")
        self.assertEqual(self.statement("S-2")["status"], "attested")
        log = self.log()
        self.assertEqual(len(log), before + 1)
        self.assertEqual(result["commit"]["commit_hash"], log[0]["commit_hash"])
        self.assertIn("from werkbank-neu", log[0]["message"])
        self.assertIn("backup: dump aussagewerk.sql", err.getvalue())
        self.assertTrue((self.root / store_module.DUMP_FILE).is_file())


# --- derived statements  --------------------------------------
#
# A statement Owner derives from statements already in the store: no Beleg of its
# own, its premises as derived_from links on itself, attested at entry.


def derived_line(text: str, targets: list, **extra) -> dict:
    record = {
        "text": text,
        "kind": "causal",
        "belege": [],
        "derived_from": list(targets),
        "derivation": "Aus den benannten Prämissen folgt der Satz.",
    }
    record.update(extra)
    return record


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class DerivedStatementTest(DatabaseWriteTest):
    SENTENCE = "Je mehr Normverletzung, desto mehr Missbilligung."

    def test_mzs_derived_statement_is_attested_and_its_links_keep_their_order(self):
        code, text = self.ingest(
            [
                derived_line(
                    self.SENTENCE,
                    ["K-2", "S-1", "K-1"],
                    derivation="Aus K-2 folgt mit S-1 und K-1 der Satz.",
                )
            ],
            by="mz",
        )
        self.assertEqual(code, 0, text)
        row = self.statement("S-2")
        self.assertEqual(row["status"], "attested")
        self.assertEqual(row["entered_by"], "mz")
        self.assertEqual(row["statement_author"], "mz")
        self.assertEqual(row["derivation"], "Aus K-2 folgt mit S-1 und K-1 der Satz.")
        self.assertEqual(store_module.as_bool(row["no_support_found"]), False)
        self.assertEqual(self.belege("S-2"), [])
        self.assertEqual(
            [(link["position"], link["type"], link["target_id"]) for link in
             self.statement_links("S-2")],
            [(0, "derived_from", "K-2"), (1, "derived_from", "S-1"), (2, "derived_from", "K-1")],
        )

    def test_it_carries_the_ruling_row_every_attestation_of_mzs_carries(self):
        code, text = self.ingest([derived_line(self.SENTENCE, ["S-1", "K-1"])], by="mz")
        self.assertEqual(code, 0, text)
        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        rulings = self.rulings_of(sitting)
        self.assertEqual(len(rulings), 1)
        self.assertEqual(rulings[0]["statement_id"], "S-2")
        self.assertEqual(rulings[0]["response"], "ja")
        self.assertTrue(rulings[0]["applied_at"])

    def test_an_agents_derived_statement_enters_proposed_and_has_no_ruling(self):
        code, text = self.ingest([derived_line(self.SENTENCE, ["S-1", "K-1"])])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement("S-2")["status"], "proposed")
        self.assertEqual(len(self.statement_links("S-2")), 2)
        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        self.assertEqual(self.rulings_of(sitting), [])

    def test_the_reader_gives_the_links_back_in_the_order_they_went_in(self):
        code, text = self.ingest(
            [derived_line(self.SENTENCE, ["K-2", "S-1", "K-1"], derivation="So folgt es.")],
            by="mz",
        )
        self.assertEqual(code, 0, text)
        statement = store_module.load_store(self.root).by_id["S-2"]
        self.assertEqual(statement.derived_from, ["K-2", "S-1", "K-1"])
        self.assertEqual(statement.derivation, "So folgt es.")

    def test_ask_shows_the_derivation_and_the_premises_show_what_rests_on_them(self):
        code, text = self.ingest(
            [derived_line(self.SENTENCE, ["S-1", "K-1"], derivation="So folgt es.")],
            by="mz",
        )
        self.assertEqual(code, 0, text)
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--store", str(self.root), "ask", "Missbilligung"])
        self.assertEqual(code, 0)
        self.assertIn("abgeleitet aus: S-1, K-1", out.getvalue())
        self.assertIn("Ableitung: So folgt es.", out.getvalue())

        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--store", str(self.root), "ask", "Sicherheit", "--limit", "40"])
        self.assertEqual(code, 0)
        body = out.getvalue()
        self.assertIn("daraus abgeleitet: S-2", body)
        # and nothing was written onto the premise itself
        self.assertEqual(self.statement_links("S-1"), [])

    def test_a_parked_premise_is_refused_and_the_act_writes_nothing(self):
        before, log_before = self.counts(), self.log()
        code, text = self.ingest([derived_line(self.SENTENCE, ["S-1", "K-8"])], by="mz")
        self.assertEqual(code, 1)
        self.assertIn("whose status is 'parked'", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)

    def test_a_missing_derivation_refuses_without_a_database_change(self):
        before, log_before = self.counts(), self.log()
        code, text = self.ingest(
            [derived_line(self.SENTENCE, ["S-1", "K-1"], derivation=None)], by="mz"
        )
        self.assertEqual(code, 1)
        self.assertIn("derived_from requires derivation", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)

    def test_a_dry_run_shows_the_links_and_the_status_and_writes_nothing(self):
        before, log_before = self.counts(), self.log()
        code, text = self.ingest(
            [derived_line(self.SENTENCE, ["S-1", "K-1"])], by="mz", write=False
        )
        self.assertEqual(code, 0, text)
        self.assertIn("abgeleitet aus: S-1, K-1", text)
        self.assertIn("S-2 · attested", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)

    def test_a_database_made_before_the_links_table_gets_it_as_its_own_commit(self):
        store_module.dolt_script(self.root, "DROP TABLE `statement_links`;\n")
        store_module.dolt(self.root, ["add", "-A"])
        store_module.dolt(self.root, ["commit", "-m", "test: without statement_links"])
        self.assertNotIn(
            "statement_links", store_module.tables_in_information_schema(self.root)
        )
        # the read side survives a store that has no such table yet
        self.assertEqual(store_module.load_store(self.root).by_id["S-1"].derived_from, [])

        code, text = self.ingest([derived_line(self.SENTENCE, ["S-1", "K-1"])], by="mz")
        self.assertEqual(code, 0, text)
        self.assertIn(
            "statement_links", store_module.tables_in_information_schema(self.root)
        )
        self.assertIn("schema: statement_links table added", text)
        messages = [
            row["message"]
            for row in self.rows("SELECT `message` FROM `dolt_log`", ("message",))
        ]
        self.assertIn(store_module.STATEMENT_LINK_TABLE_COMMIT, messages)
        self.assertTrue(messages[0].startswith("ingest: 1 statements"))
        self.assertEqual(store_module.ensure_statement_link_table(self.root), [])
        self.assertEqual(len(self.statement_links("S-2")), 2)

    def test_the_table_refuses_a_link_type_outside_the_vocabulary(self):
        with self.assertRaises(Exception):
            store_module.dolt_script(
                self.root,
                "INSERT INTO `statement_links` VALUES ('S-1', 0, 'folgt_aus', 'K-1');\n",
            )


class ApplyWriteTest(DatabaseWriteTest):
    def test_every_response_of_the_rubric_reaches_its_record(self):
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)

        self.assertEqual(self.statement("K-1")["status"], "attested")
        self.assertEqual(self.statement("K-4")["status"], "corrected")
        self.assertEqual(self.statement("K-5")["status"], "rejected")
        self.assertEqual(self.statement("K-5")["repair"], "sentence")
        self.assertEqual(self.statement("K-6")["status"], "rejected")
        self.assertEqual(self.statement("K-6")["repair"], "beleg")
        self.assertEqual(self.statement("K-7")["status"], "parked")
        self.assertEqual(self.statement("K-7")["relevance"], "niedrig")
        # A skip is not a decision: the record stays proposed.
        self.assertEqual(self.statement("Q-1")["status"], "proposed")

    def test_the_rulings_are_a_row_each_in_mzs_order_and_stamped_applied(self):
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)
        rulings = self.rulings_of("batch_09")
        self.assertEqual([r["position"] for r in rulings], [1, 2, 3, 4, 5, 6])
        self.assertEqual(
            [r["statement_id"] for r in rulings],
            ["K-1", "K-4", "K-5", "K-6", "K-7", "Q-1"],
        )
        self.assertTrue(all(r["applied_at"] for r in rulings))
        self.assertEqual(rulings[0]["note"], "Gut so.")
        self.assertEqual(rulings[4]["relevance_override"], "niedrig")

    def test_a_correction_replaces_the_sentence_and_keeps_the_first_one(self):
        before = self.statement("K-4")["text"]
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)
        row = self.statement("K-4")
        self.assertEqual(row["text"], "Erster Satz der Korrektur.")
        self.assertEqual(row["text_original"], before)
        # Owner's wording now stands, so the sentence is his (statement_author).
        self.assertEqual(row["statement_author"], "mz")

    def test_a_two_line_correction_becomes_a_sibling_sharing_the_belege(self):
        parent_belege = self.belege("K-4")
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)
        sibling = self.statement("K-4b")
        self.assertEqual(sibling["text"], "Zweiter Satz der Korrektur.")
        self.assertEqual(sibling["status"], "corrected")
        self.assertEqual(sibling["entered_by"], "mz")
        self.assertEqual(sibling["home_file"], "inbox/inbox_K.jsonl")
        self.assertIn("Split aus K-4", sibling["origin"])
        got = self.belege("K-4b")
        self.assertEqual(
            [(b["doc_id"], b["text_start"], b["quote"]) for b in got],
            [(b["doc_id"], b["text_start"], b["quote"]) for b in parent_belege],
        )
        # One row per judged id: the sibling is not a second ruling.
        self.assertEqual(
            self.rows(
                "SELECT `statement_id` FROM `rulings` WHERE `statement_id` = 'K-4b'",
                ("statement_id",),
            ),
            [],
        )

    def test_the_sitting_row_records_the_hand_over_and_when_it_landed(self):
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)
        row = self.sitting("batch_09")[0]
        self.assertEqual(row["rulings_file"], "checks/rulings_batch_09.jsonl")
        self.assertEqual(row["kind"], "batch")
        self.assertTrue(row["applied_at"])

    def test_the_commit_names_the_act_the_sitting_and_the_counts(self):
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)
        self.assertEqual(
            self.head(),
            "apply: sitting batch_09 · 6 rulings · ja 1, korrigieren 1, fehler_a 1, "
            "fehler_b 1, park 1, skip 1",
        )

    def test_the_notes_are_visible_through_notes(self):
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--store", str(self.root), "notes", "--run", "batch_09"])
        self.assertEqual(code, 0)
        printed = out.getvalue()
        self.assertIn("Gut so.", printed)
        self.assertIn("Mehr Kontext, bitte.", printed)
        self.assertIn("K-1", printed)

    def test_a_second_apply_of_the_same_sitting_is_refused(self):
        code, text = self.apply("batch_09", EVERY_RESPONSE)
        self.assertEqual(code, 0, text)
        after = self.counts()
        head = self.head()

        code, text = self.apply_again("batch_09")
        self.assertEqual(code, 1)
        self.assertIn("applied", text)
        self.assertIn("batch_09", text)
        self.assertEqual(self.counts(), after)
        self.assertEqual(self.head(), head)

    def test_a_partial_rulings_file_applies_once_and_then_no_more(self):
        # A sitting still open: three served, one ruled so far.  Owner says apply;
        # it lands, and the same sitting cannot land a second time.
        self.select("batch_10", limit=3)
        self.assertEqual(self.sitting("batch_10")[0]["served"], 3)
        served = [
            json.loads(line)["id"]
            for line in (self.root / "checks" / "task_batch_10.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        code, text = self.apply("batch_10", [{"id": served[0], "response": "ja"}])
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement(served[0])["status"], "attested")
        self.assertEqual(len(self.rulings_of("batch_10")), 1)

        code, text = self.apply_again("batch_10")
        self.assertEqual(code, 1)
        self.assertIn("batch_10", text)

    def test_apply_refuses_korrigieren_without_a_corrected_text_and_writes_nothing(self):
        before, log_before = self.counts(), self.log()
        code, text = self.apply(
            "batch_09",
            [{"id": "K-1", "response": "ja"}, {"id": "K-4", "response": "korrigieren"}],
        )
        self.assertEqual(code, 1)
        self.assertIn("korrigieren without corrected_text", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)
        self.assertEqual(self.statement("K-1")["status"], "proposed")

    def test_apply_refuses_a_ruling_on_a_record_the_store_does_not_hold(self):
        before = self.counts()
        code, text = self.apply("batch_09", [{"id": "NIRGENDS-1", "response": "ja"}])
        self.assertEqual(code, 1)
        self.assertIn("no record", text)
        self.assertEqual(self.counts(), before)

    def test_a_dry_run_over_the_database_writes_nothing(self):
        before, log_before = self.counts(), self.log()
        code, text = self.apply("batch_09", EVERY_RESPONSE, write=False)
        self.assertEqual(code, 0, text)
        self.assertIn("DRY RUN", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)


# --- verwerfen: rejected without an error asserted  ----------


class VerwerfenTest(DatabaseWriteTest):
    """The seventh response, its reason, and the migration that lets it land."""

    def test_verwerfen_rejects_and_names_no_repair(self):
        code, text = self.apply("batch_13", VERWERFEN_SITTING)
        self.assertEqual(code, 0, text)
        row = self.statement("K-1")
        self.assertEqual(row["status"], "rejected")
        self.assertIsNone(row["repair"])
        self.assertEqual(row["grund"], "Von einer besseren Aussage abgelöst.")

    def test_the_grund_is_on_the_statement_and_on_the_ruling(self):
        code, text = self.apply("batch_13", VERWERFEN_SITTING)
        self.assertEqual(code, 0, text)
        rulings = {row["statement_id"]: row for row in self.rulings_of("batch_13")}
        self.assertEqual(
            rulings["K-1"]["grund"], "Von einer besseren Aussage abgelöst."
        )
        self.assertEqual(rulings["K-1"]["response"], "verwerfen")
        # The note is Owner's and the grund is the ruling's: neither stands in for
        # the other, so a ruling with only a grund has no note.
        self.assertIsNone(rulings["K-1"]["note"])

    def test_a_grund_on_a_park_is_stored_the_same_way(self):
        code, text = self.apply("batch_13", VERWERFEN_SITTING)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement("K-2")["status"], "parked")
        self.assertEqual(self.statement("K-2")["grund"], "Nur ein Beispiel.")
        rulings = {row["statement_id"]: row for row in self.rulings_of("batch_13")}
        self.assertEqual(rulings["K-2"]["grund"], "Nur ein Beispiel.")

    def test_a_ruling_without_a_grund_leaves_the_column_empty(self):
        code, text = self.apply("batch_13", VERWERFEN_SITTING)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.statement("K-3")["status"], "attested")
        self.assertIsNone(self.statement("K-3")["grund"])
        rulings = {row["statement_id"]: row for row in self.rulings_of("batch_13")}
        self.assertIsNone(rulings["K-3"]["grund"])

    def test_verwerfen_without_a_grund_is_refused_and_writes_nothing(self):
        before, log_before = self.counts(), self.log()
        code, text = self.apply(
            "batch_14",
            [{"id": "K-1", "response": "ja"}, {"id": "K-2", "response": "verwerfen"}],
        )
        self.assertEqual(code, 1)
        self.assertIn("verwerfen without a grund", text)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.log(), log_before)
        self.assertEqual(self.statement("K-1")["status"], "proposed")

    def test_the_dry_run_shows_the_grund_of_every_ruling_that_carries_one(self):
        code, text = self.apply("batch_13", VERWERFEN_SITTING, write=False)
        self.assertEqual(code, 0, text)
        self.assertIn("grund: Von einer besseren Aussage abgelöst.", text)
        self.assertIn("grund: Nur ein Beispiel.", text)
        self.assertIn("no repair — the rejection asserts no error", text)

    def test_ask_shows_the_grund_the_apply_wrote(self):
        code, text = self.apply("batch_13", VERWERFEN_SITTING)
        self.assertEqual(code, 0, text)
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["--store", str(self.root), "ask", "Aussage 1", "--all"])
        self.assertEqual(code, 0)
        printed = out.getvalue()
        self.assertIn("K-1 · rejected", printed)
        self.assertIn("grund: Von einer besseren Aussage abgelöst.", printed)

    def test_a_database_made_before_the_columns_gets_them_as_their_own_commits(self):
        store_module.dolt_script(
            self.root,
            "ALTER TABLE `statements` DROP COLUMN `grund`;\n"
            "ALTER TABLE `rulings` DROP COLUMN `grund`;\n"
            + store_module.RULING_RESPONSE_DROP_CHECK
            + "ALTER TABLE `rulings` ADD CONSTRAINT `rulings_response_vocab` CHECK ("
            "`response` IN ('ja', 'korrigieren', 'fehler_a', 'fehler_b', 'park', "
            "'skip'));\n",
        )
        store_module.dolt(self.root, ["add", "-A"])
        store_module.dolt(self.root, ["commit", "-m", "test: without grund"])
        self.assertNotIn(
            "grund", store_module.columns_in_information_schema(self.root, "statements")
        )
        self.assertNotIn(
            "verwerfen", store_module.create_table_ddl(self.root, "rulings")
        )
        rows_before = self.counts()

        code, text = self.apply("batch_13", VERWERFEN_SITTING)
        self.assertEqual(code, 0, text)
        self.assertIn(
            "grund", store_module.columns_in_information_schema(self.root, "statements")
        )
        self.assertIn(
            "grund", store_module.columns_in_information_schema(self.root, "rulings")
        )
        self.assertIn("verwerfen", store_module.create_table_ddl(self.root, "rulings"))
        messages = [
            row["message"]
            for row in self.rows("SELECT `message` FROM `dolt_log`", ("message",))
        ]
        self.assertIn(store_module.STATEMENT_COLUMNS_COMMIT, messages)
        self.assertIn(store_module.RULING_COLUMNS_COMMIT, messages)
        self.assertIn(store_module.RULING_RESPONSE_VOCAB_COMMIT, messages)
        # The migration touches no data: the same rows, and the second call
        # finds nothing left to do.
        self.assertEqual(rows_before["statements"], self.counts()["statements"])
        self.assertEqual(store_module.ensure_ruling_columns(self.root), [])
        self.assertEqual(store_module.ensure_statement_columns(self.root), [])
        self.assertEqual(
            self.statement("K-1")["grund"], "Von einer besseren Aussage abgelöst."
        )

    def test_mzs_own_entry_migrates_the_rulings_table_before_it_writes(self):
        # Owner's entry writes a rulings row, and the INSERT names every column
        # the table has today: a store made before `grund` must be migrated by
        # the act rather than broken by it.
        store_module.dolt_script(
            self.root, "ALTER TABLE `rulings` DROP COLUMN `grund`;\n"
        )
        store_module.dolt(self.root, ["add", "-A"])
        store_module.dolt(self.root, ["commit", "-m", "test: rulings without grund"])

        code, text = self.ingest(
            [
                ingestion_line(
                    "Eine Aussage nach der Migration.",
                    "doc_one",
                    fixture_sets.QUOTE_ONE,
                    "Werk Owner",
                )
            ],
            by="mz",
        )
        self.assertEqual(code, 0, text)
        self.assertIn(
            "grund", store_module.columns_in_information_schema(self.root, "rulings")
        )
        sitting = f"door_{datetime.now(timezone.utc).date().isoformat()}"
        self.assertEqual(self.rulings_of(sitting)[0]["response"], "ja")

    def test_the_column_refuses_a_response_outside_the_vocabulary(self):
        with self.assertRaises(Exception):
            store_module.dolt_script(
                self.root,
                "INSERT INTO `rulings` (`sitting`, `position`, `statement_id`, "
                "`response`) VALUES ('batch_x', 1, 'K-1', 'vielleicht');\n",
            )


# --- the history, which is where earlier wordings live ----------------------


class WordingsTest(DatabaseWriteTest):
    def test_two_corrections_in_two_sittings_leave_three_wordings_in_the_history(self):
        first = self.statement("K-1")["text"]
        code, text = self.apply(
            "batch_11",
            [{"id": "K-1", "response": "korrigieren", "corrected_text": "Zweiter Wortlaut."}],
        )
        self.assertEqual(code, 0, text)
        code, text = self.apply(
            "batch_12",
            [{"id": "K-1", "response": "korrigieren", "corrected_text": "Dritter Wortlaut."}],
        )
        self.assertEqual(code, 0, text)

        history = store_module.wordings(self.root, "K-1")
        self.assertEqual(
            [entry["text"] for entry in history],
            [first, "Zweiter Wortlaut.", "Dritter Wortlaut."],
        )
        self.assertTrue(all(entry["commit_date"] for entry in history))
        self.assertIn("import: phase-1 files", history[0]["message"])
        self.assertIn("apply: sitting batch_11", history[1]["message"])
        self.assertIn("apply: sitting batch_12", history[2]["message"])
        # text_original keeps the FIRST wording, not the second-to-last.
        self.assertEqual(self.statement("K-1")["text_original"], first)

    def test_notes_history_prints_them(self):
        code, text = self.apply(
            "batch_11",
            [{"id": "K-1", "response": "korrigieren", "corrected_text": "Zweiter Wortlaut."}],
        )
        self.assertEqual(code, 0, text)
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(
                ["--store", str(self.root), "notes", "--id", "K-1", "--history"]
            )
        self.assertEqual(code, 0)
        printed = out.getvalue()
        self.assertIn("Zweiter Wortlaut.", printed)
        self.assertIn("apply: sitting batch_11", printed)
        self.assertIn("2 wordings", printed)

    def test_a_statement_nobody_corrected_has_one_wording(self):
        history = store_module.wordings(self.root, "K-3")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["text"], self.statement("K-3")["text"])

    # -- the command line: two sittings, three wordings, notes above them

    def correct_twice(self) -> str:
        """Correct K-1 in two applied sittings.  Returns the first wording."""
        first = self.statement("K-1")["text"]
        for sitting, wording, note in (
            ("batch_11", "Zweiter Wortlaut.", "So noch nicht ganz."),
            ("batch_12", "Dritter Wortlaut.", "Jetzt stimmt es."),
        ):
            code, text = self.apply(
                sitting,
                [
                    {
                        "id": "K-1",
                        "response": "korrigieren",
                        "corrected_text": wording,
                        "note": note,
                    }
                ],
            )
            self.assertEqual(code, 0, text)
        return first

    def notes_history(self, statement_id: str = "K-1", store=None, json_out: bool = False):
        argv = ["--store", str(store or self.root), "notes", "--id", statement_id, "--history"]
        if json_out:
            argv.append("--json")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_notes_history_lists_three_wordings_oldest_first(self):
        first = self.correct_twice()
        code, printed, _ = self.notes_history()
        self.assertEqual(code, 0, printed)
        self.assertIn("3 wordings", printed)

        # The notes stand above the wordings; the wordings are the tail.
        head, wordings = printed.split("3 wordings", 1)
        self.assertIn("So noch nicht ganz.", head)
        self.assertIn("Jetzt stimmt es.", head)
        places = [
            wordings.index(text)
            for text in (first, "Zweiter Wortlaut.", "Dritter Wortlaut.")
        ]
        self.assertEqual(places, sorted(places))
        self.assertLess(
            wordings.index("import: phase-1 files"), wordings.index("apply: sitting batch_11")
        )
        self.assertLess(
            wordings.index("apply: sitting batch_11"), wordings.index("apply: sitting batch_12")
        )
        # each wording under the date of the commit that wrote it
        for entry in store_module.wordings(self.root, "K-1"):
            self.assertIn(str(entry["commit_date"]), wordings)

    def test_notes_history_json_puts_the_wordings_under_history(self):
        first = self.correct_twice()
        code, printed, _ = self.notes_history(json_out=True)
        self.assertEqual(code, 0, printed)
        payload = json.loads(printed)
        self.assertEqual(payload["id"], "K-1")
        self.assertEqual(
            [entry["text"] for entry in payload["history"]],
            [first, "Zweiter Wortlaut.", "Dritter Wortlaut."],
        )
        self.assertEqual(
            [entry["note"] for entry in payload["notes"] if entry["kind"] == "sitting note"],
            ["So noch nicht ganz.", "Jetzt stimmt es."],
        )

    def test_over_the_files_the_flag_says_where_earlier_wordings_are_instead(self):
        files_only = fixture_sets.build(Path(self.where.name) / "files_only")
        code, printed, error = self.notes_history(store=files_only)
        self.assertEqual(code, 1)
        self.assertIn("text_original", error)
        self.assertIn("the store's history", error)
        # nothing printed before the refusal: no notes with the wordings missing
        self.assertEqual(printed, "")

    def test_over_the_files_the_helper_says_where_earlier_wordings_are_instead(self):
        files_only = fixture_sets.build(Path(self.where.name) / "files_only")
        with self.assertRaises(store_module.StoreError) as caught:
            store_module.wordings(files_only, "K-1")
        self.assertIn("text_original", str(caught.exception))


# --- Select ------------------------------------------------------------------


class SelectWriteTest(DatabaseWriteTest):
    def test_select_registers_the_sitting_and_commits_the_act(self):
        code, text = self.select("batch_20", limit=3)
        self.assertEqual(code, 0, text)
        row = self.sitting("batch_20")[0]
        self.assertEqual(row["task_file"], "checks/task_batch_20.jsonl")
        self.assertEqual(row["kind"], "batch")
        self.assertEqual(row["served"], 3)
        self.assertIsNone(row["rulings_file"])
        self.assertIsNone(row["applied_at"])
        self.assertEqual(self.head(), "select: sitting batch_20 · 3 served")

    def test_select_still_writes_its_three_seam_files(self):
        code, text = self.select("batch_20", limit=3)
        self.assertEqual(code, 0, text)
        for name in ("task_batch_20.jsonl", "batch_20_key.jsonl", "_plan_batch_20.json"):
            self.assertTrue((self.root / "checks" / name).is_file(), name)

    def test_select_changes_no_record(self):
        before = {
            row["id"]: row["status"]
            for row in self.rows("SELECT `id`, `status` FROM `statements`", ("id", "status"))
        }
        code, text = self.select("batch_20", limit=3)
        self.assertEqual(code, 0, text)
        after = {
            row["id"]: row["status"]
            for row in self.rows("SELECT `id`, `status` FROM `statements`", ("id", "status"))
        }
        self.assertEqual(after, before)

    def test_the_seeded_draw_is_the_same_draw_twice_over_the_database(self):
        code, text = self.select("batch_21", limit=3, seed=7)
        self.assertEqual(code, 0, text)
        code, text = self.select("batch_22", limit=3, seed=7)
        self.assertEqual(code, 0, text)

        def served(run: str) -> list:
            return [
                json.loads(line)["id"]
                for line in (self.root / "checks" / f"task_{run}.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            ]

        self.assertEqual(served("batch_21"), served("batch_22"))
        self.assertEqual(len(served("batch_21")), 3)

    def test_a_database_made_before_the_two_columns_gets_them(self):
        # The store that is already in use was created without task_file and
        # served.  Registering a sitting in it is a schema change first — a
        # development act (L6), swept into the same commit and named in it.
        store_module.dolt_script(
            self.root,
            "ALTER TABLE `sittings` DROP COLUMN `task_file`;\n"
            "ALTER TABLE `sittings` DROP COLUMN `served`;\n",
        )
        self.assertNotIn("served", store_module.dolt_columns(self.root, "sittings"))
        code, text = self.select("batch_25", limit=2)
        self.assertEqual(code, 0, text)
        self.assertIn("served", store_module.dolt_columns(self.root, "sittings"))
        self.assertEqual(self.sitting("batch_25")[0]["served"], 2)
        self.assertIn("schema: sittings.task_file, sittings.served", self.head())

    # -- naming the sitting when Owner leaves --run out, over the database

    def test_without_run_the_next_batch_is_named_from_table_and_files_together(self):
        code, text = self.select("batch_20", limit=3)
        self.assertEqual(code, 0, text)
        code, text = self.select(None, limit=2)
        self.assertEqual(code, 0, text)
        self.assertIn("select batch_21", text)
        self.assertEqual(self.sitting("batch_21")[0]["served"], 2)
        self.assertTrue((self.root / "checks" / "task_batch_21.jsonl").is_file())

    def test_without_run_the_sittings_table_alone_is_enough_once_the_files_are_gone(self):
        code, text = self.select("batch_30", limit=2)
        self.assertEqual(code, 0, text)
        # The phase-1 seam files are gone; only the `sittings` row still
        # names batch_30 (store.py's `rulings_files` documents exactly this
        # store: a database whose phase-1 files are gone).
        for name in ("task_batch_30.jsonl", "batch_30_key.jsonl", "_plan_batch_30.json"):
            (self.root / "checks" / name).unlink()
        code, text = self.select(None, limit=2)
        self.assertEqual(code, 0, text)
        self.assertIn("select batch_31", text)
        self.assertEqual(self.sitting("batch_31")[0]["served"], 2)

    def test_the_calibration_flag_names_the_next_calibration_over_the_database(self):
        code, text = self.select("calibration_01", limit=2)
        self.assertEqual(code, 0, text)
        code, text = self.select(None, limit=2, calibration=True)
        self.assertEqual(code, 0, text)
        self.assertIn("select calibration_02", text)
        row = self.sitting("calibration_02")[0]
        self.assertEqual(row["kind"], "calibration")
        self.assertEqual(row["served"], 2)


# --- what a SQL literal must never change -----------------------------------


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class SqlLiteralRoundTripTest(unittest.TestCase):
    """Byte in, the same byte out — through a real column, not through a mock."""

    HARD = [
        "einfach",
        "Absatz\n\nAbsatz",
        "Tabulator\tund Zeilenumbruch\n",
        "Backslash \\ und \\\\ und \\n als drei Zeichen",
        "Apostroph ' und zwei '' und \" und «Guillemets» und »deutsche«",
        "Prozent %, Unterstrich _, Semikolon ; und -- kein Kommentar",
        "ä ö ü ß Ä Ö Ü — – … „quote“ ‚single'",
        "NUL-freier Rest \x1a und \r\n als Zeilenende",
    ]

    def test_every_awkward_string_survives_a_column_and_a_json_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "stores"
            (root / "db").mkdir(parents=True)
            (root / "schema.json").write_text(
                json.dumps(fixture_sets.SCHEMA, ensure_ascii=False), encoding="utf-8"
            )
            store_module.dolt(
                root,
                ["init", "--name", store_module.DOLT_NAME, "--email", store_module.dolt_email()],
            )
            store_module.dolt_script(root, import_files.schema_sql())
            rows = [
                {
                    "id": f"Z-{number}",
                    "text": text,
                    "status": "proposed",
                    "legacy_json": {"echo": text},
                }
                for number, text in enumerate(self.HARD)
            ]
            store_module.dolt_act(
                root,
                "\n".join(
                    store_module.insert_statements(
                        "statements", ("id", "text", "status", "legacy_json"), rows
                    )
                ),
                "test: round trip",
            )
            back = {
                row["id"]: row
                for row in store_module.dolt_rows(
                    root, "SELECT `id`, `text`, `legacy_json` FROM `statements`"
                )
            }
            for row in rows:
                self.assertEqual(back[row["id"]]["text"], row["text"], repr(row["text"]))
                self.assertEqual(back[row["id"]]["legacy_json"], {"echo": row["text"]})

    def test_an_update_escapes_the_same_way_an_insert_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "stores"
            (root / "db").mkdir(parents=True)
            (root / "schema.json").write_text(
                json.dumps(fixture_sets.SCHEMA, ensure_ascii=False), encoding="utf-8"
            )
            store_module.dolt(
                root,
                ["init", "--name", store_module.DOLT_NAME, "--email", store_module.dolt_email()],
            )
            store_module.dolt_script(root, import_files.schema_sql())
            store_module.dolt_act(
                root,
                "\n".join(
                    store_module.insert_statements(
                        "statements",
                        ("id", "text", "status"),
                        [{"id": "Z-1", "text": "vorher", "status": "proposed"}],
                    )
                ),
                "test: one row",
            )
            for text in self.HARD:
                store_module.dolt_script(
                    root,
                    store_module.update_sql("statements", {"text": text}, {"id": "Z-1"}),
                )
                back = store_module.dolt_rows(
                    root, "SELECT `text` FROM `statements` WHERE `id` = 'Z-1'", ("text",)
                )
                self.assertEqual(back[0]["text"], text, repr(text))


if __name__ == "__main__":
    unittest.main()
