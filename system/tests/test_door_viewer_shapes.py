"""The JSON the Beleg viewer reads, pinned, and read in one Dolt call.

The viewer (repository beleg-viewer) reads the Aussagewerk only through the
door: `belege --doc <doc_id> [--all] --json` per paper, `statement show <id>
... --full --json` for its overview, and `waiting list|show --json` for what
waits in the waiting room.  These tests fix the keys and their order in each
answer, so a change to any of them is a decision somebody takes, never a
side effect.  And they count the dolt processes a read starts: one.
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import cli, presenter, segmentations, store  # noqa: E402

BELEGE_DOC_KEYS = ["doc_id", "scope", "outside_scope", "statements"]
BELEGE_DOC_STATEMENT_KEYS = [
    "id", "text", "text_lang", "status", "kind", "belege_here", "belege_elsewhere",
]
PASSAGE_HERE_KEYS = ["position", "text_start", "text_end", "quote", "printed_pages", "verified"]
TABLE_HERE_KEYS = [
    "position", "table_index", "row_header", "column_header", "cell_value",
    "printed_pages", "verified",
]
ELSEWHERE_KEYS = ["doc_id", "work", "printed_pages"]

SHOW_KEYS = ["roots", "depth", "nodes", "edges", "warnings"]
NODE_KEYS = [
    "id", "available", "text", "status", "discussable", "statement_author", "kind",
    "home", "derivation", "note", "metadata", "terms", "segmentation", "belege",
    "negative_findings", "links", "chain", "distance", "expanded", "cycle",
]
NODE_BELEG_FIRST_KEYS = ["statement_id", "position", "shape", "locator"]
LINK_KEYS = ["link_type", "direction", "phrase", "id", "text", "status", "position", "available"]
EDGE_KEYS = ["from", "to", "link_type", "position", "cycle", "dangling"]

WAITING_LIST_KEYS = ["waiting_room", "notes"]
WAITING_NOTE_KEYS = ["name", "kind", "title", "records", "unreadable", "statement_ids", "problems"]
WAITING_SHOW_KEYS = ["name", "kind", "title", "statement_ids", "problems", "records"]
WAITING_RECORD_KEYS = ["line", "record", "problems", "text"]

PASSAGE = {
    "doc_id": "zot_v",
    "text_start": 100,
    "text_end": 130,
    "quote": "Die Stelle im Viewer-Papier.",
    "printed_pages": ["12"],
    "work": "Example (2020). Kapitel 14",
    "verified": {"ts": "2026-09-10T17:17:01Z", "trace_id": "t", "route": "native"},
}
VIEWER = [
    {
        "id": "V-1",
        "text": "Eine vorgeschlagene Aussage mit einer Stelle und einer Tabellenzelle.",
        "text_lang": "de",
        "kind": "causal",
        "composition": "atomic",
        "status": "proposed",
        "belege": [
            PASSAGE,
            {
                "doc_id": "zot_v",
                "table": 2,
                "row": "Gruppe A",
                "column": "Mittelwert",
                "value": "3.4",
                "printed_pages": ["13"],
                "work": "Example (2020). Kapitel 14",
            },
        ],
    },
    {
        "id": "V-2",
        "text": "An attested statement with Belege in two papers.",
        "text_lang": "en",
        "kind": "definition",
        "composition": "atomic",
        "status": "attested",
        "belege": [
            dict(PASSAGE, text_start=40, text_end=60, quote="Earlier."),
            dict(PASSAGE, doc_id="zot_w", quote="Elsewhere."),
        ],
    },
]
WAITING_NOTE = (
    "# Eine Ernte\n\n```jsonl\n"
    + json.dumps({"text": "Ein Satz.", "belege": [{k: PASSAGE[k] for k in ("doc_id", "text_start", "text_end", "quote")}]})
    + "\n```\n"
)


def run(root: Path, *words: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--store", str(root), *words])
    return code, out.getvalue() + err.getvalue()


def answer(root: Path, *words: str):
    code, out = run(root, *words, "--json")
    assert code == 0, out
    return json.loads(out)


class Counted:
    """Every dolt process a block of code starts, by its first two arguments."""

    def __enter__(self):
        self.calls = []
        real = store.dolt

        def counted(root, args, *rest, **kwargs):
            self.calls.append(" ".join(args[:2]))
            return real(root, args, *rest, **kwargs)

        self.patch = mock.patch.object(store, "dolt", counted)
        self.patch.__enter__()
        return self

    def __exit__(self, *exc):
        return self.patch.__exit__(*exc)


@unittest.skipUnless(shutil.which(store.DOLT) is not None, f"no dolt binary at {store.DOLT}")
class ViewerReadsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        master = fixture_store.build(Path(cls.tmp.name) / "master")
        fixture_store._write_jsonl(master / "inbox" / "inbox_V.jsonl", VIEWER)
        ids = Path(cls.tmp.name) / "ids.txt"
        ids.write_text("S-1\nS-5\nV-1\nV-2\n", encoding="utf-8")
        code, out = run(master, "import-files", "--ids-file", str(ids), "--write")
        assert code == 0, out
        store.dolt_act(
            master,
            "\n".join(
                store.insert_statements(
                    "statement_links",
                    store.STATEMENT_LINK_COLUMNS,
                    [{"statement_id": "V-2", "position": 1, "type": "supports", "target_id": "V-1"}],
                )
            ),
            "test: V-2 supports V-1",
        )
        payload = Path(cls.tmp.name) / "payload.json"
        payload.write_text(json.dumps(segmentations.empty_payload()), encoding="utf-8")
        code, out = run(master, "segmentations", "create", "S-1", str(payload), "--by", "agent", "--write")
        assert code == 0, out
        (master / "waiting").mkdir()
        (master / "waiting" / "ernte-20260925.md").write_text(WAITING_NOTE, encoding="utf-8")
        (master / "waiting" / "beleg-add-v-1-20260925.jsonl").write_text(
            json.dumps({"doc_id": "zot_v", "text_start": 1, "text_end": 5, "quote": "Satz"}) + "\n",
            encoding="utf-8",
        )
        cls.master = master

    def setUp(self):
        self.tmp_case = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_case.cleanup)
        self.root = Path(self.tmp_case.name) / "stores"
        shutil.copytree(self.master, self.root)

    # --- one dolt process per read -------------------------------------------

    def test_the_store_is_loaded_in_one_dolt_call_with_its_segmentations(self):
        with Counted() as counted:
            loaded = store.load_store(self.root)
        self.assertEqual(counted.calls, ["sql -q"])
        self.assertEqual([row["statement_id"] for row in loaded.segmentation_rows], ["S-1"])
        self.assertEqual(
            loaded.by_id["V-2"].record["statement_links"], [{"type": "supports", "target": "V-1"}]
        )
        self.assertEqual(sorted(loaded.by_id), ["S-1", "S-5", "V-1", "V-2"])

    def test_each_viewer_read_starts_one_dolt_process(self):
        for words in (
            ("belege", "--doc", "zot_v", "--json"),
            ("belege", "--doc", "zot_v", "--all", "--json"),
            ("statement", "show", "V-1", "--full", "--json"),
            ("statement", "show", "V-1", "V-2", "S-1", "S-404", "--full", "--json"),
            ("statement", "belege", "V-1", "V-2", "S-404"),
            ("derivation", "V-1"),
            ("ask", "Aussage"),
        ):
            with Counted() as counted:
                code, out = run(self.root, *words)
            self.assertEqual(code, 0, out)
            self.assertEqual(counted.calls, ["sql -q"], words)

    def test_the_rulings_are_read_in_one_dolt_call(self):
        with Counted() as counted:
            rulings = store.load_rulings(self.root)
        self.assertEqual(counted.calls, ["sql -q"])
        self.assertTrue(rulings)

    def test_several_result_sets_come_back_in_order_empty_ones_included(self):
        first, empty, nulls = store.dolt_result_sets(
            self.root,
            [
                "SELECT `id` FROM `statements` ORDER BY `id`",
                "SELECT `id` FROM `statements` WHERE 1 = 0",
                "SELECT `id`, `confidence` FROM `statements` WHERE `id` = 'V-1'",
            ],
            [None, ("id",), ("id", "confidence")],
        )
        self.assertEqual([row["id"] for row in first], ["S-1", "S-5", "V-1", "V-2"])
        self.assertEqual(empty, [])
        self.assertEqual(nulls, [{"id": "V-1", "confidence": None}])

    def test_a_database_older_than_a_table_is_read_as_before(self):
        # Reading migrates nothing: a store without statement_links has no
        # links, one without segmentations has none, and both still read.
        full = store.load_store(self.root)
        store.dolt_script(self.root, "DROP TABLE `statement_links`;")
        with Counted() as counted:
            older = store.load_store(self.root)
        self.assertEqual(len(counted.calls), 3)  # the one call, the catalogue, the rest
        self.assertNotIn("statement_links", older.by_id["V-2"].record)
        self.assertIsNone(older.segmentation_rows)
        for sid in ("S-1", "S-5", "V-1"):
            self.assertEqual(older.by_id[sid].record, full.by_id[sid].record)
        shown = answer(self.root, "statement", "show", "S-1")
        self.assertEqual(shown["nodes"][0]["segmentation"]["approval_state"], "draft")

        store.dolt_script(self.root, "DROP TABLE `segmentations`;")
        without = answer(self.root, "statement", "show", "S-1")
        self.assertIsNone(without["nodes"][0]["segmentation"])

    # --- belege --doc --json ---------------------------------------------------

    def test_belege_by_document_keeps_its_shape(self):
        found = answer(self.root, "belege", "--doc", "zot_v", "--all")
        self.assertEqual(list(found), BELEGE_DOC_KEYS)
        self.assertEqual((found["doc_id"], found["scope"], found["outside_scope"]), ("zot_v", "all", 0))
        self.assertEqual([item["id"] for item in found["statements"]], ["V-2", "V-1"])
        for item in found["statements"]:
            self.assertEqual(list(item), BELEGE_DOC_STATEMENT_KEYS)
            for beleg in item["belege_elsewhere"]:
                self.assertEqual(list(beleg), ELSEWHERE_KEYS)
        passage, cell = found["statements"][1]["belege_here"]
        self.assertEqual(list(passage), PASSAGE_HERE_KEYS)
        self.assertEqual(list(cell), TABLE_HERE_KEYS)
        self.assertEqual(passage["verified"]["route"], "native")
        self.assertEqual(
            found["statements"][0]["belege_elsewhere"],
            [{"doc_id": "zot_w", "work": "Example (2020). Kapitel 14", "printed_pages": ["12"]}],
        )

    # --- statement show --json -------------------------------------------------

    def test_one_id_answers_byte_for_byte_as_before(self):
        loaded = store.load_store(self.root)
        for full in (True, False):
            expected = presenter.dumps(presenter.statement_answer(loaded, "V-1", 0), full) + "\n"
            words = ["statement", "show", "V-1", "--json"] + (["--full"] if full else [])
            code, out = run(self.root, *words)
            self.assertEqual((code, out), (0, expected))

    def test_one_id_keeps_its_shape(self):
        shown = answer(self.root, "statement", "show", "V-1", "--full")
        self.assertEqual(list(shown), SHOW_KEYS)
        self.assertEqual((shown["roots"], shown["depth"], shown["edges"], shown["warnings"]), (["V-1"], 0, [], []))
        (node,) = shown["nodes"]
        self.assertEqual(list(node), NODE_KEYS)
        self.assertEqual(list(node["terms"]), ["indexed", "occurrences"])
        for beleg in node["belege"]:
            self.assertEqual(list(beleg)[:4], NODE_BELEG_FIRST_KEYS)
            self.assertEqual(list(beleg)[-2:], ["verified", "trimmed"])
        self.assertEqual([beleg["shape"] for beleg in node["belege"]], ["passage", "table"])
        self.assertEqual([list(link) for link in node["links"]], [LINK_KEYS])

    def test_several_ids_are_one_answer_in_the_order_given(self):
        shown = answer(self.root, "statement", "show", "V-2", "S-1", "V-1", "V-2", "--full")
        self.assertEqual(list(shown), SHOW_KEYS)
        self.assertEqual(shown["roots"], ["V-2", "S-1", "V-1"])
        self.assertEqual([node["id"] for node in shown["nodes"]], ["V-2", "S-1", "V-1"])
        self.assertEqual([node["distance"] for node in shown["nodes"]], [0, 0, 0])
        self.assertEqual(shown["warnings"], [])
        for node in shown["nodes"]:
            self.assertEqual(list(node), NODE_KEYS)
        # Each node is the object the id alone gets.
        for node in shown["nodes"]:
            alone = answer(self.root, "statement", "show", node["id"], "--full")["nodes"][0]
            self.assertEqual(node, alone)

    def test_several_ids_with_depth_follow_links_once(self):
        shown = answer(self.root, "statement", "show", "S-1", "V-2", "--depth", "1")
        self.assertEqual(shown["roots"], ["S-1", "V-2"])
        self.assertEqual([node["id"] for node in shown["nodes"]], ["S-1", "V-2", "V-1"])
        self.assertEqual([list(edge) for edge in shown["edges"]], [EDGE_KEYS])
        code, out = run(self.root, "statement", "show", "S-1", "V-2", "--depth", "1")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("S-1, V-2 and the statements their links name · link depth 1\n"))

    def test_an_unknown_id_is_reported_in_its_place_and_fails_nothing(self):
        shown = answer(self.root, "statement", "show", "V-1", "S-404", "Q-9", "--full")
        self.assertEqual(shown["roots"], ["V-1", "S-404", "Q-9"])
        self.assertEqual(
            [(node["id"], node["available"]) for node in shown["nodes"]],
            [("V-1", True), ("S-404", False), ("Q-9", False)],
        )
        unknown = shown["nodes"][1]
        self.assertEqual(list(unknown), NODE_KEYS)
        self.assertEqual(
            {key: unknown[key] for key in NODE_KEYS if key not in ("id", "available")},
            {
                "text": None, "status": None, "discussable": None, "statement_author": None,
                "kind": None, "home": None, "derivation": None, "note": None, "metadata": {},
                "terms": {"indexed": [], "occurrences": []}, "segmentation": None,
                "belege": [], "negative_findings": [], "links": [],
                "chain": {"others": 0, "reach": 0, "upstream": [], "downstream": [], "lateral": []},
                "distance": 0, "expanded": False, "cycle": False,
            },
        )
        self.assertEqual(
            shown["warnings"],
            [
                "S-404: no statement with this id in this store",
                "Q-9: no statement with this id in this store",
            ],
        )
        code, out = run(self.root, "statement", "show", "V-1", "S-404")
        self.assertEqual(code, 0)
        self.assertIn("\nS-404 · no statement with this id in this store\n", out)
        self.assertTrue(out.endswith("Warnings:\n  S-404: no statement with this id in this store\n"))

    # --- waiting list|show --json ----------------------------------------------

    def test_the_waiting_room_read_keeps_its_shape(self):
        listed = answer(self.root, "waiting", "list")
        self.assertEqual(list(listed), WAITING_LIST_KEYS)
        self.assertEqual(
            listed["notes"],
            [
                {
                    "name": "beleg-add-v-1-20260925.jsonl", "kind": "beleg_add", "title": None,
                    "records": 1, "unreadable": 0, "statement_ids": ["V-1"], "problems": [],
                },
                {
                    "name": "ernte-20260925.md", "kind": "harvest_note", "title": "Eine Ernte",
                    "records": 1, "unreadable": 0, "statement_ids": None, "problems": [],
                },
            ],
        )
        for note in listed["notes"]:
            self.assertEqual(list(note), WAITING_NOTE_KEYS)
            shown = answer(self.root, "waiting", "show", note["name"])
            self.assertEqual(list(shown), WAITING_SHOW_KEYS)
            for record in shown["records"]:
                self.assertEqual(list(record), WAITING_RECORD_KEYS)
        shown = answer(self.root, "waiting", "show", "ernte-20260925.md")
        self.assertEqual(shown["records"][0]["line"], 4)
        self.assertEqual(shown["records"][0]["record"]["belege"][0]["quote"], PASSAGE["quote"])

    def test_no_read_commits_anything(self):
        log = "SELECT COUNT(*) AS `n` FROM `dolt_log`"
        before = store.dolt_rows(self.root, log, ("n",))
        answer(self.root, "belege", "--doc", "zot_v")
        answer(self.root, "statement", "show", "V-1", "V-2", "S-404")
        answer(self.root, "waiting", "list")
        answer(self.root, "waiting", "show", "ernte-20260925.md")
        self.assertEqual(store.dolt_rows(self.root, log, ("n",)), before)


if __name__ == "__main__":
    unittest.main()
