"""Tests for the exact-id derivation reader.

The graph intentionally contains an old inactive premise, a shared premise,
and a stored verification block.  The read must show all of them but never
mutate a store or call a Belegwerk door.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import cli, derivation, store  # noqa: E402


def run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(argv)
    return code, out.getvalue()


class DerivationReadTest(unittest.TestCase):
    ROOT = {
        "id": "S-6",
        "text": "Die Schlussfolgerung folgt aus zwei Zwischenschlüssen.",
        "status": "attested",
        "belege": [],
        "statement_links": [
            {"type": "derived_from", "target": "S-7"},
            {"type": "derived_from", "target": "S-8"},
        ],
        "derivation": "S-7 und S-8 verbinden die beiden Voraussetzungen.",
    }
    LEFT = {
        "id": "S-7",
        "text": "Der erste Zwischenschluss folgt aus der gemeinsamen Prämisse.",
        "status": "attested",
        "belege": [],
        "statement_links": [{"type": "derived_from", "target": "S-9"}],
        "derivation": "S-9 liefert den ersten Zwischenschluss.",
    }
    RIGHT = {
        "id": "S-8",
        "text": "Der zweite Zwischenschluss folgt aus derselben Prämisse.",
        "status": "parked",
        "belege": [],
        "statement_links": [{"type": "derived_from", "target": "S-9"}],
        "derivation": "S-9 liefert den zweiten Zwischenschluss.",
    }
    SHARED = {
        "id": "S-9",
        "text": "Die gemeinsame Prämisse steht im Text.",
        "status": "proposed",
        "belege": [
            {
                "doc_id": "zot_shared",
                "text_start": 20,
                "text_end": 40,
                "quote": "Die gemeinsame Prämisse steht im Text.",
                "printed_pages": ["12"],
                "work": "Beispielwerk",
                "verified": {"exact": True, "route": "native", "checked_at": "stored"},
            }
        ],
    }

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_graph(self, *records: dict) -> None:
        path = self.root / "inbox" / "inbox_derivation.jsonl"
        path.write_text(
            "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
            encoding="utf-8",
        )

    def graph(self, depth: int) -> dict:
        self.write_graph(self.ROOT, self.LEFT, self.RIGHT, self.SHARED)
        loaded = store.load_store(self.root)
        return derivation.build_graph(loaded, "S-6", depth)

    def test_depth_one_contains_only_the_immediate_premises(self):
        graph = self.graph(1)
        self.assertEqual([node["id"] for node in graph["nodes"]], ["S-6", "S-7", "S-8"])
        self.assertEqual(derivation.premises(graph["nodes"][0]), ["S-7", "S-8"])
        self.assertFalse(graph["nodes"][1]["expanded"])
        # The boundary node still names its premise, as a preview only.
        self.assertEqual(derivation.premises(graph["nodes"][1]), ["S-9"])

    def test_depth_zero_shows_only_the_requested_conclusion(self):
        graph = self.graph(0)
        self.assertEqual([node["id"] for node in graph["nodes"]], ["S-6"])
        self.assertEqual(graph["edges"], [])
        self.assertFalse(graph["nodes"][0]["expanded"])

    def test_shared_premise_is_one_node_with_every_incoming_pointer(self):
        graph = self.graph(2)
        shared = next(node for node in graph["nodes"] if node["id"] == "S-9")
        self.assertEqual(
            [(edge["from"], edge["position"]) for edge in graph["edges"] if edge["to"] == "S-9"],
            [("S-7", 1), ("S-8", 1)],
        )
        self.assertEqual(shared["belege"][0]["verified"]["exact"], True)
        self.assertEqual(len([node for node in graph["nodes"] if node["id"] == "S-9"]), 1)
        self.assertTrue(any(warning.startswith("S-8: status 'parked'") for warning in graph["warnings"]))

    def test_a_shorter_shared_path_expands_its_outgoing_links_once(self):
        root = dict(
            self.ROOT,
            statement_links=[
                {"type": "derived_from", "target": "S-7"},
                {"type": "derived_from", "target": "S-9"},
            ],
        )
        shared = dict(
            self.SHARED,
            statement_links=[{"type": "derived_from", "target": "S-10"}],
            derivation="S-10 ist die Voraussetzung der gemeinsamen Prämisse.",
        )
        leaf = {
            "id": "S-10",
            "text": "Die tiefe Prämisse steht im Text.",
            "status": "attested",
            "belege": [],
        }
        self.write_graph(root, self.LEFT, shared, leaf)
        graph = derivation.build_graph(store.load_store(self.root), "S-6", 3)
        self.assertEqual(
            [edge for edge in graph["edges"] if edge["from"] == "S-9"],
            [
                {
                    "from": "S-9",
                    "to": "S-10",
                    "link_type": "derived_from",
                    "position": 1,
                    "cycle": False,
                    "dangling": False,
                }
            ],
        )
        shared_node = next(node for node in graph["nodes"] if node["id"] == "S-9")
        self.assertEqual(shared_node["distance"], 1)
        self.assertEqual(
            [edge["from"] for edge in graph["edges"] if edge["to"] == "S-10"], ["S-9"]
        )

    def test_cycle_is_visible_and_never_followed_forever(self):
        left = dict(self.LEFT, statement_links=[{"type": "derived_from", "target": "S-6"}])
        self.write_graph(self.ROOT, left, self.RIGHT)
        graph = derivation.build_graph(store.load_store(self.root), "S-6", 20)
        self.assertEqual([node["id"] for node in graph["nodes"]], ["S-6", "S-7", "S-8", "S-9"])
        self.assertTrue(any(edge["cycle"] for edge in graph["edges"]))
        self.assertTrue(next(node for node in graph["nodes"] if node["id"] == "S-6")["cycle"])

    def test_dangling_premise_is_a_visible_node(self):
        root = dict(self.ROOT, statement_links=[{"type": "derived_from", "target": "S-404"}])
        self.write_graph(root)
        graph = derivation.build_graph(store.load_store(self.root), "S-6", 1)
        missing = next(node for node in graph["nodes"] if node["id"] == "S-404")
        self.assertFalse(missing["available"])
        self.assertIn("dangling derived_from pointer", graph["warnings"][0])

    def test_unknown_root_is_a_clean_error(self):
        with self.assertRaises(store.StoreError) as caught:
            derivation.build_graph(store.load_store(self.root), "S-404", 1)
        self.assertEqual(str(caught.exception), "no statement 'S-404' in this store")

    def test_old_record_without_a_derivation_remains_readable(self):
        root = dict(self.ROOT)
        del root["derivation"]
        self.write_graph(root, self.LEFT, self.RIGHT, self.SHARED)
        graph = derivation.build_graph(store.load_store(self.root), "S-6", 1)
        self.assertIn("Ableitung: not recorded (older record)", "\n".join(derivation.render(graph, False)))

    def test_cli_json_exposes_recorded_document_page_and_verification_without_a_refresh(self):
        self.write_graph(self.ROOT, self.LEFT, self.RIGHT, self.SHARED)
        code, output = run_cli(
            ["--store", str(self.root), "derivation", "S-6", "--depth", "2", "--json"]
        )
        self.assertEqual(code, 0)
        payload = json.loads(output)
        shared = next(node for node in payload["nodes"] if node["id"] == "S-9")
        beleg = shared["belege"][0]
        self.assertEqual(beleg["doc_id"], "zot_shared")
        self.assertEqual(beleg["printed_pages"], ["12"])
        self.assertEqual(beleg["verified"]["route"], "native")

    def test_cli_marks_stored_verification_as_recorded(self):
        self.write_graph(self.ROOT, self.LEFT, self.RIGHT, self.SHARED)
        code, output = run_cli(["--store", str(self.root), "derivation", "S-6", "--depth", "2"])
        self.assertEqual(code, 0)
        self.assertIn("doc zot_shared 20–40", output)
        self.assertIn("printed pages 12", output)
        self.assertIn("recorded verification", output)
        self.assertNotIn("freshly", output)

    def test_full_preserves_a_long_recorded_quote(self):
        long_quote = "Q" * 260
        shared = dict(self.SHARED, belege=[dict(self.SHARED["belege"][0], quote=long_quote)])
        self.write_graph(self.ROOT, self.LEFT, self.RIGHT, shared)
        graph = derivation.build_graph(store.load_store(self.root), "S-6", 2)
        brief = "\n".join(derivation.render(graph, False))
        complete = "\n".join(derivation.render(graph, True))
        self.assertNotIn(long_quote, brief)
        self.assertIn(long_quote, complete)


if __name__ == "__main__":
    unittest.main()
