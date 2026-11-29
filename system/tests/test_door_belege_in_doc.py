"""`belege --doc`: every statement with a Beleg in one document (door/belege_in_doc.py)."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import cli, store  # noqa: E402

VERIFIED = {
    "ts": "2026-09-10T17:17:01.019906Z",
    "trace_id": "20260910-b96eebf3",
    "pdf_sha256": "a" * 64,
    "route": "native",
}


def passage(doc, start, end, quote, pages, work="Example (2020). Kapitel 14", verified=None):
    beleg = {
        "doc_id": doc,
        "text_start": start,
        "text_end": end,
        "quote": quote,
        "printed_pages": pages,
        "work": work,
    }
    if verified:
        beleg["verified"] = dict(verified)
    return beleg


# Document zot_a holds Belege of five statements of every kind of status; P-6
# has its only Beleg in zot_b and must never show for zot_a.
PAPER = [
    {
        "id": "P-1",
        "text": "Eine vorgeschlagene Aussage mit Belegen in zwei Dokumenten.",
        "text_lang": "de",
        "kind": "causal",
        "status": "proposed",
        "belege": [
            passage("zot_a", 500, 520, "Stelle fünfhundert.", ["12"], verified=VERIFIED),
            passage("zot_b", 10, 20, "Anderswo.", ["7", "8"], work="Example (2008). Kapitel 15"),
        ],
    },
    {
        "id": "P-2",
        "text": "An attested statement with two Belege in the same document.",
        "text_lang": "en",
        "kind": "definition",
        "status": "attested",
        "belege": [
            passage("zot_a", 900, 950, "The later passage.", ["14"]),
            passage("zot_a", 100, 130, "The earlier passage.", ["10"], verified=VERIFIED),
            {
                "evidence_id": "BC01",
                "source": "evidence/backward_conventionalism.md",
                "work": "Kraftfeld",
                "printed_pages": ["709"],
            },
        ],
    },
    {
        "id": "P-3",
        "text": "Eine verworfene Aussage, deren Beleg ganz vorne steht.",
        "kind": "causal",
        "status": "rejected",
        "belege": [passage("zot_a", 50, 60, "Ganz vorne.", ["9"])],
    },
    {
        "id": "P-4",
        "text": "Eine geparkte Aussage.",
        "kind": "classification",
        "status": "parked",
        "belege": [passage("zot_a", 300, 310, "Geparkt.", ["11"])],
    },
    {
        "id": "P-5",
        "text": "Eine Aussage aus einer Tabellenzelle.",
        "kind": "item",
        "status": "proposed",
        "belege": [
            {
                "doc_id": "zot_a",
                "table": 2,
                "row": "Gruppe A",
                "column": "Mittelwert",
                "value": "3.4",
                "printed_pages": ["13"],
                "work": "Example (2020). Kapitel 14",
            }
        ],
    },
    {
        "id": "P-6",
        "text": "Eine korrigierte Aussage nur in einem anderen Dokument.",
        "kind": "causal",
        "status": "corrected",
        "belege": [passage("zot_b", 30, 40, "Nur dort.", ["9"])],
    },
    {
        "id": "P-7",
        "text": "Eine Vermutung mit einem Beleg an derselben Stelle wie P-2.",
        "kind": "causal",
        "status": "conjectured",
        "belege": [passage("zot_a", 100, 130, "The earlier passage.", ["10"])],
    },
]


def build(root: Path) -> Path:
    fixture_store.build(root)
    fixture_store._write_jsonl(root / "inbox" / "inbox_P.jsonl", PAPER)
    return root


def run(root: Path, *words: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--store", str(root), "belege", *words])
    return code, out.getvalue() + err.getvalue()


def answer(root: Path, *words: str) -> dict:
    code, output = run(root, *words, "--json")
    assert code == 0, output
    return json.loads(output)


def fingerprint(root: Path) -> dict:
    """Every file under the store, by content: a read must leave it as it was."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


class BelegeInDocTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = build(Path(self.tmp.name) / "stores")

    def test_discussable_statements_in_the_order_of_their_first_beleg_here(self):
        found = answer(self.root, "--doc", "zot_a")
        self.assertEqual(found["doc_id"], "zot_a")
        self.assertEqual(found["scope"], "discussable")
        # P-2 and P-7 both start at 100: the id decides.  Passages before the
        # table cell; P-3 (rejected) and P-4 (parked) are left out and counted.
        self.assertEqual([s["id"] for s in found["statements"]], ["P-2", "P-7", "P-1", "P-5"])
        self.assertEqual(found["outside_scope"], 2)

    def test_all_adds_parked_and_rejected(self):
        found = answer(self.root, "--doc", "zot_a", "--all")
        self.assertEqual(found["scope"], "all")
        self.assertEqual(found["outside_scope"], 0)
        self.assertEqual(
            [(s["id"], s["status"]) for s in found["statements"]],
            [
                ("P-3", "rejected"),
                ("P-2", "attested"),
                ("P-7", "conjectured"),
                ("P-4", "parked"),
                ("P-1", "proposed"),
                ("P-5", "proposed"),
            ],
        )

    def test_a_statement_appears_once_with_all_its_belege_here_in_text_order(self):
        found = answer(self.root, "--doc", "zot_a")
        ids = [s["id"] for s in found["statements"]]
        self.assertEqual(ids.count("P-2"), 1)
        p2 = found["statements"][0]
        self.assertEqual(
            {key: p2[key] for key in ("id", "text", "text_lang", "status", "kind")},
            {
                "id": "P-2",
                "text": "An attested statement with two Belege in the same document.",
                "text_lang": "en",
                "status": "attested",
                "kind": "definition",
            },
        )
        self.assertEqual(
            p2["belege_here"],
            [
                {
                    "position": 1,
                    "text_start": 100,
                    "text_end": 130,
                    "quote": "The earlier passage.",
                    "printed_pages": ["10"],
                    "verified": VERIFIED,
                },
                {
                    "position": 0,
                    "text_start": 900,
                    "text_end": 950,
                    "quote": "The later passage.",
                    "printed_pages": ["14"],
                    "verified": None,
                },
            ],
        )

    def test_belege_elsewhere_name_document_work_and_pages(self):
        found = {s["id"]: s for s in answer(self.root, "--doc", "zot_a")["statements"]}
        self.assertEqual(
            found["P-1"]["belege_elsewhere"],
            [{"doc_id": "zot_b", "work": "Example (2008). Kapitel 15", "printed_pages": ["7", "8"]}],
        )
        # An extraction-era Beleg names no document: it stands with doc_id null.
        self.assertEqual(
            found["P-2"]["belege_elsewhere"],
            [{"doc_id": None, "work": "Kraftfeld", "printed_pages": ["709"]}],
        )
        self.assertEqual(found["P-5"]["belege_elsewhere"], [])

    def test_a_table_beleg_carries_its_cell(self):
        found = {s["id"]: s for s in answer(self.root, "--doc", "zot_a")["statements"]}
        self.assertEqual(
            found["P-5"]["belege_here"],
            [
                {
                    "position": 0,
                    "table_index": 2,
                    "row_header": "Gruppe A",
                    "column_header": "Mittelwert",
                    "cell_value": "3.4",
                    "printed_pages": ["13"],
                    "verified": None,
                }
            ],
        )

    def test_quotes_are_never_trimmed(self):
        long_quote = "Wort " * 100
        records = [dict(PAPER[0], belege=[passage("zot_c", 0, len(long_quote), long_quote, ["1"])])]
        fixture_store._write_jsonl(self.root / "inbox" / "inbox_P.jsonl", records)
        found = answer(self.root, "--doc", "zot_c")
        self.assertEqual(found["statements"][0]["belege_here"][0]["quote"], long_quote)

    def test_a_document_nobody_cites_answers_empty_and_says_what_silence_means(self):
        found = answer(self.root, "--doc", "zot_nobody")
        self.assertEqual(found["statements"], [])
        self.assertEqual(found["outside_scope"], 0)
        code, output = run(self.root, "--doc", "zot_nobody")
        self.assertEqual(code, 0)
        self.assertIn("0 statements with a Beleg here", output)
        self.assertIn("says nothing about what the document holds", output)

    def test_text_output_names_the_scope_and_the_left_out(self):
        code, output = run(self.root, "--doc", "zot_a")
        self.assertEqual(code, 0)
        lines = output.splitlines()
        self.assertEqual(lines[0], "zot_a · 4 statements with a Beleg here · discussable set")
        self.assertIn("2 more statements with a Beleg here are parked or rejected", lines[1])
        self.assertIn("P-2 · attested · An attested statement", output)
        self.assertIn("  here: 100–130 · printed pages 10 · position 1", output)
        self.assertIn("  here: table 2, row Gruppe A, column Mittelwert", output)
        self.assertIn("  elsewhere: Kraftfeld · no document (extraction era)", output)

    def test_reading_writes_nothing(self):
        before = fingerprint(self.root)
        answer(self.root, "--doc", "zot_a", "--all")
        run(self.root, "--doc", "zot_a")
        self.assertEqual(fingerprint(self.root), before)

    def test_the_doc_is_required_and_may_not_be_blank(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["--store", str(self.root), "belege"])
        self.assertEqual(raised.exception.code, 2)
        code, output = run(self.root, "--doc", "  ")
        self.assertEqual(code, 1)
        self.assertIn("--doc needs a document id", output)


@unittest.skipUnless(shutil.which(store.DOLT) is not None, f"no dolt binary at {store.DOLT}")
class BelegeInDocDoltTest(unittest.TestCase):
    """The same answer out of the database, with the belege table's positions."""

    def test_database_answers_as_the_files_do_and_commits_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = build(Path(temporary) / "stores")
            files_answer = answer(root, "--doc", "zot_a", "--all")
            ids = Path(temporary) / "ids.txt"
            ids.write_text("".join(record["id"] + "\n" for record in PAPER), encoding="utf-8")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = cli.main(
                    ["--store", str(root), "import-files", "--ids-file", str(ids), "--write"]
                )
            self.assertEqual(code, 0)
            self.assertTrue(store.has_database(root))
            log = "SELECT COUNT(*) AS `n` FROM `dolt_log`"
            before = store.dolt_rows(root, log, ("n",))
            dolt_answer = answer(root, "--doc", "zot_a", "--all")
            self.assertEqual(store.dolt_rows(root, log, ("n",)), before)
            self.assertEqual(dolt_answer, files_answer)


if __name__ == "__main__":
    unittest.main()
