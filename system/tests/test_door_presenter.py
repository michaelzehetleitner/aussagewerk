"""The one statement object of the read verbs (system/door/presenter.py).

ask, statement show and derivation answer with the same object; the verb only
chooses the statements, the direction and the depth.  The file-store tests
cover links, Belege, terms and expansion; the database tests cover the stored
segmentations, which only a database holds.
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import cli, presenter, segmentations, store  # noqa: E402

LINK_KEYS = ["link_type", "direction", "phrase", "id", "text", "status", "position", "available"]
NODE_KEYS = [
    "id",
    "available",
    "text",
    "status",
    "discussable",
    "statement_author",
    "kind",
    "home",
    "derivation",
    "note",
    "metadata",
    "terms",
    "segmentation",
    "belege",
    "negative_findings",
    "links",
    "chain",
    "distance",
    "expanded",
    "cycle",
]


def run_cli(root: Path, *words: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--store", str(root), *words])
    return code, out.getvalue() + err.getvalue()


def json_of(root: Path, *words: str):
    code, out = run_cli(root, *words, "--json")
    assert code == 0, out
    return json.loads(out)


def node_of(answer: dict, statement_id: str) -> dict:
    found = [node for node in answer["nodes"] if node["id"] == statement_id]
    assert len(found) == 1, (statement_id, [node["id"] for node in answer["nodes"]])
    return found[0]


def links_of(node: dict, link_type: str | None = None, direction: str | None = None):
    return [
        link
        for link in node["links"]
        if (link_type is None or link["link_type"] == link_type)
        and (direction is None or link["direction"] == direction)
    ]


# Two derived statements over the fixture store, one of them also contradicting
# a statement; an old record that names a merge target and its components, one
# of which no statement has.
DERIVED = {
    "id": "S-6",
    "text": "Je mehr Normverletzung, desto mehr Missbilligung.",
    "kind": "causal",
    "composition": "atomic",
    "status": "attested",
    "statement_author": "mz",
    "no_support_found": False,
    "belege": [],
    "statement_links": [
        {"type": "derived_from", "target": "S-4"},
        {"type": "derived_from", "target": "S-1"},
    ],
    "derivation": "Aus S-4 folgt mit S-1 der Satz.",
}
SECOND = {
    "id": "S-7",
    "text": "Ein zweiter abgeleiteter Satz über den Sollwert.",
    "kind": "causal",
    "composition": "atomic",
    "status": "proposed",
    "statement_author": "llm",
    "belege": [],
    "statement_links": [
        {"type": "derived_from", "target": "S-1"},
        {"type": "derived_from", "target": "S-6"},
        {"type": "contradicts", "target": "X-2"},
    ],
    "derivation": "S-1 und S-6 zusammen.",
}
OLD = {
    "id": "X-3",
    "text": "Ein alter zusammengesetzter Satz.",
    "kind": "classification",
    "composition": "compound",
    "status": "proposed",
    "belege": [
        {
            "doc_id": "zot_old",
            "text_start": 5,
            "text_end": 9,
            "quote": "alt.",
            "printed_pages": ["3"],
            "work": "Altwerk",
            "verified": {"ts": "2026-09-01T10:00:00Z", "route": "native", "exact": True},
        }
    ],
    "merge_candidate": {"target_id": "S-5", "target_text": "ein älterer Wortlaut"},
    "components": ["S-1", "S-404"],
    "tier": 2,
    "terms": ["T-1", "T-999"],
}


def segmentation_row(
    statement_id: str,
    text: str,
    row_id: str,
    approval_state: str = "draft",
    stale: bool = False,
    updated_at: str = "2026-09-15T10:00:00Z",
) -> dict:
    needle = "Sicherheits-Sollwert"
    start = text.index(needle)
    word = text.index("Sicherheit vor")
    payload = {
        "coverage": {
            "substatements": "complete",
            "term_occurrences": "partial",
            "relations": "unstarted",
            "scalar_readings": "unstarted",
        },
        "substatements": [
            {
                "id": "s1",
                "text": text,
                "text_kind": "verbatim",
                "spans": [{"start": 0, "end": len(text), "text": text}],
            }
        ],
        "term_occurrences": [
            {
                "id": "t1",
                "label": needle,
                "spans": [{"start": start, "end": start + len(needle), "text": needle}],
                "substatement_ids": ["s1"],
                "term_id": "T-1",
            },
            {
                "id": "t2",
                "label": "Sicherheit",
                "spans": [{"start": word, "end": word + 10, "text": "Sicherheit"}],
                "substatement_ids": ["s1"],
            },
        ],
        "relations": [],
        "scalar_readings": [],
    }
    return {
        "id": row_id,
        "statement_id": statement_id,
        "approval_state": approval_state,
        "schema_version": 1,
        "payload": payload,
        "statement_text_hash": segmentations.statement_hash(text + (" alt" if stale else "")),
        "created_by": "agent",
        "created_at": "2026-09-15T09:00:00Z",
        "updated_by": "agent",
        "updated_at": updated_at,
        "origin": "test",
    }


class StatementObjectTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")
        self.write_records(DERIVED, SECOND, OLD)

    def write_records(self, *records: dict) -> None:
        path = self.root / "inbox" / "inbox_links.jsonl"
        path.write_text(
            "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
            encoding="utf-8",
        )

    def loaded(self):
        return store.load_store(self.root)

    # --- the terms ------------------------------------------------------------

    def test_ask_json_resolves_index_term_ids_to_their_labels(self):
        answer = json_of(self.root, "ask", "Sollwert")
        first = node_of(answer, "S-1")
        self.assertEqual(
            first["terms"]["indexed"],
            [
                {
                    "term_id": "T-1",
                    "label": "Sicherheits-Sollwert",
                    "label_alt": "security set point",
                    "resolved": True,
                },
                {
                    "term_id": "T-2",
                    "label": "benötigte Sicherheit",
                    "label_alt": None,
                    "resolved": True,
                },
            ],
        )
        self.assertNotIn("terms", first["metadata"])

    def test_an_unknown_term_id_stays_unresolved_and_nothing_is_invented(self):
        old = node_of(json_of(self.root, "statement", "show", "X-3"), "X-3")
        self.assertEqual(
            old["terms"]["indexed"][1],
            {"term_id": "T-999", "label": None, "label_alt": None, "resolved": False},
        )

    def test_the_search_still_reads_only_the_sentence_and_the_index_labels(self):
        # S-5 is found through its term's label, S-6 is not found by a word
        # that only a linked statement carries.
        found = json_of(self.root, "ask", "security set point")["roots"]
        self.assertEqual(sorted(found), ["S-1", "S-5", "X-3"])
        self.assertEqual(json_of(self.root, "ask", "Ausmaß")["roots"], ["S-1"])

    # --- the segmentation -------------------------------------------------------

    def test_a_statement_without_a_segmentation_carries_null(self):
        first = node_of(json_of(self.root, "ask", "Sollwert"), "S-1")
        self.assertIsNone(first["segmentation"])
        self.assertEqual(first["terms"]["occurrences"], [])

    def test_the_best_segmentation_is_shown_with_its_approval_state_and_staleness(self):
        text = fixture_store.STATEMENTS[0]["text"]
        rows = [
            segmentation_row("S-1", text, "SEG-1", approval_state="attested", stale=True),
            segmentation_row("S-1", text, "SEG-2"),
            segmentation_row("S-1", text, "SEG-3", updated_at="2026-09-14T10:00:00Z"),
        ]
        reader = presenter.Reader(self.loaded(), segmentation_rows=rows)
        node = reader.answer(["S-1"])["nodes"][0]
        shown = node["segmentation"]
        # Current wording outranks an attested but stale analysis; among two
        # current drafts the later change wins.
        self.assertEqual(shown["id"], "SEG-2")
        self.assertEqual(shown["approval_state"], "draft")
        self.assertFalse(shown["stale"])
        self.assertEqual(shown["schema_version"], 1)
        self.assertEqual(shown["other_segmentation_ids"], ["SEG-3", "SEG-1"])
        for area in ("coverage", *presenter.SEGMENTATION_AREAS):
            self.assertIn(area, shown)
        self.assertEqual(shown["coverage"]["term_occurrences"], "partial")

    def test_term_occurrences_are_resolved_and_stay_marked_draft(self):
        text = fixture_store.STATEMENTS[0]["text"]
        reader = presenter.Reader(
            self.loaded(), segmentation_rows=[segmentation_row("S-1", text, "SEG-2")]
        )
        node = reader.answer(["S-1"])["nodes"][0]
        resolved, bare = node["terms"]["occurrences"]
        self.assertEqual(resolved["occurrence_id"], "t1")
        self.assertEqual(resolved["surface"], "Sicherheits-Sollwert")
        self.assertEqual(resolved["term_id"], "T-1")
        self.assertEqual(resolved["label"], "Sicherheits-Sollwert")
        self.assertEqual(resolved["label_alt"], "security set point")
        self.assertTrue(resolved["resolved"])
        self.assertEqual(resolved["substatement_ids"], ["s1"])
        start = text.index("Sicherheits-Sollwert")
        self.assertEqual(resolved["spans"][0]["start"], start)
        self.assertEqual(resolved["approval_state"], "draft")
        self.assertEqual(resolved["segmentation_id"], "SEG-2")
        # "Sicherheit" matches no label exactly and has no term_id: unresolved,
        # although T-2's label contains the word.
        self.assertIsNone(bare["term_id"])
        self.assertIsNone(bare["label"])
        self.assertFalse(bare["resolved"])
        body = "\n".join(presenter.render_node(node, full=False))
        self.assertIn("segmentation: SEG-2 · draft — Entwurf, nicht geprüft", body)
        self.assertIn("term T-1 Sicherheits-Sollwert / security set point", body)
        self.assertIn("t2 «Sicherheit»", body)
        self.assertIn("no term id", body)

    def test_a_draft_never_changes_the_status_of_its_statement(self):
        text = fixture_store.STATEMENTS[0]["text"]
        reader = presenter.Reader(
            self.loaded(), segmentation_rows=[segmentation_row("S-1", text, "SEG-2")]
        )
        node = reader.answer(["S-1"])["nodes"][0]
        self.assertEqual(node["status"], "attested")
        self.assertEqual(node["segmentation"]["approval_state"], "draft")

    def test_a_stale_segmentation_is_shown_and_marked_stale(self):
        text = fixture_store.STATEMENTS[0]["text"]
        reader = presenter.Reader(
            self.loaded(),
            segmentation_rows=[segmentation_row("S-1", text, "SEG-1", stale=True)],
        )
        node = reader.answer(["S-1"])["nodes"][0]
        self.assertTrue(node["segmentation"]["stale"])
        body = "\n".join(presenter.render_node(node, full=False))
        self.assertIn("STALE", body)

    def test_a_file_store_reads_no_segmentations(self):
        reader = presenter.Reader(self.loaded())
        self.assertEqual(reader.segmentations_of("S-1"), [])

    # --- the links --------------------------------------------------------------

    def test_premises_and_derived_statements_are_previews_with_type_and_direction(self):
        node = node_of(json_of(self.root, "statement", "show", "S-6"), "S-6")
        self.assertEqual(
            links_of(node, "derived_from", "outgoing"),
            [
                {
                    "link_type": "derived_from",
                    "direction": "outgoing",
                    "phrase": "abgeleitet aus",
                    "id": "S-4",
                    "text": fixture_store.STATEMENTS[3]["text"],
                    "status": "conjectured",
                    "position": 1,
                    "available": True,
                },
                {
                    "link_type": "derived_from",
                    "direction": "outgoing",
                    "phrase": "abgeleitet aus",
                    "id": "S-1",
                    "text": fixture_store.STATEMENTS[0]["text"],
                    "status": "attested",
                    "position": 2,
                    "available": True,
                },
            ],
        )
        self.assertEqual(
            links_of(node, "derived_from", "incoming"),
            [
                {
                    "link_type": "derived_from",
                    "direction": "incoming",
                    "phrase": "daraus abgeleitet",
                    "id": "S-7",
                    "text": SECOND["text"],
                    "status": "proposed",
                    "position": 2,
                    "available": True,
                }
            ],
        )
        for link in node["links"]:
            self.assertEqual(list(link), LINK_KEYS)

    def test_a_premise_shows_every_statement_derived_from_it(self):
        node = node_of(json_of(self.root, "statement", "show", "S-1"), "S-1")
        self.assertEqual(
            [link["id"] for link in links_of(node, "derived_from", "incoming")],
            ["S-6", "S-7"],
        )
        _, text = run_cli(self.root, "statement", "show", "S-1")
        self.assertIn("daraus abgeleitet: S-6, S-7", text)
        self.assertIn(f"    S-6 · attested · {DERIVED['text']}", text)

    def test_the_other_stored_link_types_appear_in_both_directions(self):
        node = node_of(json_of(self.root, "statement", "show", "X-3"), "X-3")
        self.assertEqual(
            [
                (link["link_type"], link["direction"], link["id"], link["available"])
                for link in node["links"]
            ],
            [
                ("merge_candidate", "outgoing", "S-5", True),
                ("components", "outgoing", "S-1", True),
                ("components", "outgoing", "S-404", False),
            ],
        )
        contradicted = node_of(json_of(self.root, "statement", "show", "X-2"), "X-2")
        self.assertEqual(
            links_of(contradicted),
            [
                {
                    "link_type": "contradicts",
                    "direction": "incoming",
                    "phrase": "widersprochen durch",
                    "id": "S-7",
                    "text": SECOND["text"],
                    "status": "proposed",
                    "position": 1,
                    "available": True,
                }
            ],
        )
        merged = node_of(json_of(self.root, "statement", "show", "S-5"), "S-5")
        self.assertEqual(
            [(link["link_type"], link["direction"], link["id"]) for link in merged["links"]],
            [("merge_candidate", "incoming", "X-3")],
        )

    def test_only_explicit_links_are_neighbours_never_similar_statements(self):
        # S-5 shares S-1's term T-1 and is linked to it by nothing.
        node = node_of(json_of(self.root, "statement", "show", "S-1"), "S-1")
        self.assertEqual(
            {(link["link_type"], link["direction"], link["id"]) for link in node["links"]},
            {
                ("derived_from", "incoming", "S-6"),
                ("derived_from", "incoming", "S-7"),
                ("components", "incoming", "X-3"),
            },
        )

    def test_a_dangling_link_is_a_visible_preview_and_a_warning(self):
        answer = json_of(self.root, "statement", "show", "X-3")
        self.assertIn(
            "S-404: dangling components pointer on X-3; no statement exists",
            answer["warnings"],
        )
        _, text = run_cli(self.root, "statement", "show", "X-3")
        self.assertIn("  Bestandteile: S-1, S-404\n", text)
        self.assertIn("    S-404 · no statement with this id\n", text)

    # --- both sides of a link, in words ------------------------------------------

    BORNE_OUT = {
        "id": "S-8",
        "text": "Ein von S-5 getragener Satz, der S-1 einschränkt.",
        "kind": "causal",
        "composition": "atomic",
        "status": "attested",
        "statement_author": "mz",
        "belege": [],
        "statement_links": [
            {"type": "supports", "target": "S-5"},
            {"type": "qualifies", "target": "S-1"},
        ],
    }

    def test_every_link_reads_in_words_from_both_of_its_sides(self):
        self.write_records(DERIVED, SECOND, OLD, self.BORNE_OUT)
        # The carrier's side: supports as Ingest writes it, the target bears
        # the carrier out, so the carrier reads "gestützt durch".
        _, text = run_cli(self.root, "statement", "show", "S-8")
        self.assertIn("  gestützt durch: S-5\n    S-5 · proposed · ", text)
        self.assertIn("  no Beleg of its own: the evidence is the statements above\n", text)
        self.assertIn("  qualifiziert: S-1\n    S-1 · attested · ", text)
        # The target's side, computed at read time and written nowhere.
        _, text = run_cli(self.root, "statement", "show", "S-5")
        self.assertIn("  stützt: S-8\n    S-8 · attested · ", text)
        _, text = run_cli(self.root, "statement", "show", "S-1")
        self.assertIn("  qualifiziert durch: S-8\n    S-8 · attested · ", text)
        _, text = run_cli(self.root, "statement", "show", "S-7")
        self.assertIn("  widerspricht: X-2\n    X-2 · proposed · ", text)
        _, text = run_cli(self.root, "statement", "show", "X-2")
        self.assertIn("  widersprochen durch: S-7\n    S-7 · proposed · ", text)
        self.assertNotIn("links:", text)
        node = node_of(json_of(self.root, "statement", "show", "S-5"), "S-5")
        self.assertEqual(
            [(link["link_type"], link["direction"], link["phrase"]) for link in node["links"]],
            [
                ("merge_candidate", "incoming", "Zusammenführung vorgeschlagen von"),
                ("supports", "incoming", "stützt"),
            ],
        )
        self.assertNotIn("statement_links", self.loaded().by_id["S-5"].record)
        self.assertEqual(
            presenter.phrase_of("erfunden", "outgoing"), "erfunden →"
        )

    # --- the chain ------------------------------------------------------------------

    def test_a_statement_names_its_whole_chain_behind_it_and_ahead(self):
        node = node_of(json_of(self.root, "statement", "show", "S-6"), "S-6")
        chain = node["chain"]
        self.assertEqual(list(chain), ["others", "reach", "upstream", "downstream", "lateral"])
        self.assertEqual((chain["others"], chain["reach"]), (7, 3))
        self.assertEqual(
            chain["upstream"],
            [
                {"id": "S-1", "status": "attested", "available": True},
                {"id": "S-4", "status": "conjectured", "available": True},
            ],
        )
        self.assertEqual([m["id"] for m in chain["downstream"]], ["S-7"])
        self.assertEqual(
            [(m["id"], m["available"]) for m in chain["lateral"]],
            [("X-3", True), ("X-2", True), ("S-5", True), ("S-404", False)],
        )
        _, text = run_cli(self.root, "statement", "show", "S-6")
        self.assertIn(
            "  Kette: 7 weitere Aussagen hängen über Verbindungen mit S-6 zusammen · "
            "bis 3 Schritte entfernt\n"
            "    worauf sie ruht: S-1, S-4\n"
            "    was auf ihr ruht: S-7\n"
            "    sonst verbunden: X-3, X-2, S-5, S-404 (kein Datensatz)\n",
            text,
        )
        # The chain stands on every node of an answer, whatever the verb.
        derived = node_of(json_of(self.root, "derivation", "S-7", "--depth", "1"), "S-6")
        self.assertEqual(derived["chain"], chain)

    def test_the_middle_of_a_chain_says_what_stands_behind_it_and_ahead(self):
        # 1 … 10 chained, 3 asked for: 2 and 1 stand behind it, 4 … 10 ahead;
        # derived_from and supports both count as resting on.
        records = [
            {
                "id": "C-1",
                "text": "Glied 1.",
                "kind": "causal",
                "composition": "atomic",
                "status": "attested",
                "belege": [],
                "no_support_found": True,
            }
        ]
        for n in range(2, 11):
            records.append(
                {
                    "id": f"C-{n}",
                    "text": f"Glied {n}.",
                    "kind": "causal",
                    "composition": "atomic",
                    "status": "parked" if n == 5 else "attested",
                    "statement_author": "mz",
                    "belege": [],
                    "statement_links": [
                        {"type": "derived_from" if n % 2 else "supports", "target": f"C-{n - 1}"}
                    ],
                    "derivation": "Folgt aus dem Glied davor.",
                }
            )
        self.write_records(*records)
        node = node_of(json_of(self.root, "statement", "show", "C-3"), "C-3")
        chain = node["chain"]
        self.assertEqual([m["id"] for m in chain["upstream"]], ["C-2", "C-1"])
        self.assertEqual(
            [m["id"] for m in chain["downstream"]], [f"C-{n}" for n in range(4, 11)]
        )
        self.assertEqual(chain["lateral"], [])
        self.assertEqual((chain["others"], chain["reach"]), (9, 7))
        _, text = run_cli(self.root, "statement", "show", "C-3")
        self.assertIn(
            "    worauf sie ruht: C-2, C-1\n"
            "    was auf ihr ruht: C-4, C-5 (parked), C-6, C-7, C-8, C-9, C-10\n",
            text,
        )
        # --depth <reach> expands the whole chain into full objects.
        whole = json_of(self.root, "statement", "show", "C-3", "--depth", str(chain["reach"]))
        self.assertEqual(
            sorted(n["id"] for n in whole["nodes"]), sorted(f"C-{n}" for n in range(1, 11))
        )
        # A hit of ask carries the same chain.
        asked = node_of(json_of(self.root, "ask", "Glied", "--limit", "20"), "C-3")
        self.assertEqual(asked["chain"], chain)

    def test_a_statement_without_links_has_an_empty_chain_and_no_chain_line(self):
        node = node_of(json_of(self.root, "statement", "show", "S-2"), "S-2")
        self.assertEqual(node["chain"], presenter.empty_chain())
        _, text = run_cli(self.root, "statement", "show", "S-2")
        self.assertNotIn("Kette", text)

    def test_an_id_no_statement_has_stands_in_the_chain_and_has_one_of_its_own(self):
        node = node_of(json_of(self.root, "statement", "show", "S-404"), "S-404")
        self.assertFalse(node["available"])
        self.assertEqual([m["id"] for m in node["chain"]["downstream"]], ["X-3"])
        self.assertEqual((node["chain"]["others"], node["chain"]["reach"]), (7, 4))

    # --- expansion ---------------------------------------------------------------

    def test_neighbours_are_not_expanded_by_default(self):
        answer = json_of(self.root, "statement", "show", "S-6")
        self.assertEqual([node["id"] for node in answer["nodes"]], ["S-6"])
        self.assertEqual(answer["edges"], [])
        self.assertEqual(answer["depth"], 0)
        self.assertFalse(answer["nodes"][0]["expanded"])
        for link in answer["nodes"][0]["links"]:
            for key in ("belege", "segmentation", "note", "links", "terms", "metadata"):
                self.assertNotIn(key, link)
        asked = json_of(self.root, "ask", "Normverletzung")
        self.assertEqual([node["id"] for node in asked["nodes"]], ["S-6"])
        self.assertEqual(asked["roots"], ["S-6"])

    def test_every_node_has_one_schema_whatever_the_verb(self):
        answers = [
            json_of(self.root, "ask", "Sollwert", "--depth", "1"),
            json_of(self.root, "statement", "show", "S-6", "--depth", "2"),
            json_of(self.root, "derivation", "S-7", "--depth", "2"),
            json_of(self.root, "statement", "show", "X-3", "--depth", "1"),
        ]
        for answer in answers:
            for node in answer["nodes"]:
                self.assertEqual(list(node), NODE_KEYS, node["id"])

    def test_statement_show_and_derivation_depth_zero_give_the_same_object(self):
        for statement_id in ("S-6", "S-1", "X-1", "X-3"):
            with self.subTest(statement_id=statement_id):
                shown = json_of(self.root, "statement", "show", statement_id)
                derived = json_of(self.root, "derivation", statement_id, "--depth", "0")
                self.assertEqual(shown, derived)
                full = json_of(self.root, "statement", "show", statement_id, "--full")
                self.assertEqual(
                    full, json_of(self.root, "derivation", statement_id, "--depth", "0", "--full")
                )
        _, shown = run_cli(self.root, "statement", "show", "S-6")
        _, derived = run_cli(self.root, "derivation", "S-6", "--depth", "0")
        self.assertEqual(derived, "Derivation of S-6 · premise depth 0\n\n" + shown)

    def test_ask_hit_is_the_same_object_statement_show_returns(self):
        asked = node_of(json_of(self.root, "ask", "Normverletzung"), "S-6")
        shown = node_of(json_of(self.root, "statement", "show", "S-6"), "S-6")
        self.assertEqual(asked, shown)

    def test_statement_show_reports_an_unknown_id_where_derivation_refuses_it(self):
        # Changed 2026-09-25 with several ids per call: an unknown id is
        # reported and refuses nothing, whether it is asked alone or with
        # others.  derivation still starts from one known conclusion.
        answer = json_of(self.root, "statement", "show", "S-404")
        self.assertEqual(answer["roots"], ["S-404"])
        self.assertEqual([node["available"] for node in answer["nodes"]], [False])
        self.assertEqual(answer["warnings"], ["S-404: no statement with this id in this store"])
        code, message = run_cli(self.root, "statement", "show", "S-404")
        self.assertEqual(code, 0)
        self.assertIn("S-404 · no statement with this id in this store", message)
        code, message = run_cli(self.root, "derivation", "S-404", "--depth", "0")
        self.assertEqual(code, 1)
        self.assertIn("no statement 'S-404' in this store", message)

    def test_a_larger_depth_expands_linked_statements_into_full_objects(self):
        answer = json_of(self.root, "statement", "show", "S-6", "--depth", "1")
        self.assertEqual([node["id"] for node in answer["nodes"]], ["S-6", "S-4", "S-1", "S-7"])
        self.assertTrue(node_of(answer, "S-6")["expanded"])
        premise = node_of(answer, "S-1")
        self.assertEqual(premise["distance"], 1)
        self.assertFalse(premise["expanded"])
        self.assertEqual(premise["belege"][0]["work"], "invented_measurement_2026")
        self.assertEqual(
            sorted((edge["from"], edge["to"], edge["link_type"]) for edge in answer["edges"]),
            [
                ("S-6", "S-1", "derived_from"),
                ("S-6", "S-4", "derived_from"),
                ("S-7", "S-6", "derived_from"),
            ],
        )

    def test_derivation_follows_only_the_premises(self):
        answer = json_of(self.root, "derivation", "S-7", "--depth", "3")
        self.assertEqual([node["id"] for node in answer["nodes"]], ["S-7", "S-1", "S-6", "S-4"])
        self.assertEqual({edge["link_type"] for edge in answer["edges"]}, {"derived_from"})
        # The contradicted statement and the old compound stay previews.
        self.assertIn("X-2", [link["id"] for link in node_of(answer, "S-7")["links"]])
        self.assertIn("X-3", [link["id"] for link in node_of(answer, "S-1")["links"]])

    def test_a_shared_premise_is_one_node(self):
        # S-7 reaches S-1 directly and through S-6.
        answer = json_of(self.root, "derivation", "S-7", "--depth", "3")
        self.assertEqual([node["id"] for node in answer["nodes"]].count("S-1"), 1)
        self.assertEqual(node_of(answer, "S-1")["distance"], 1)
        self.assertEqual(
            sorted(edge["from"] for edge in answer["edges"] if edge["to"] == "S-1"),
            ["S-6", "S-7"],
        )
        everything = json_of(self.root, "statement", "show", "S-1", "--depth", "4")
        ids = [node["id"] for node in everything["nodes"]]
        self.assertEqual(len(ids), len(set(ids)))
        edges = [(edge["from"], edge["to"], edge["link_type"]) for edge in everything["edges"]]
        self.assertEqual(len(edges), len(set(edges)))

    def test_ask_hits_sharing_a_linked_statement_expand_it_once(self):
        answer = json_of(self.root, "ask", "abgeleitet", "--all", "--depth", "1")
        self.assertEqual(answer["roots"], ["S-7"])
        # Both hits name S-1: S-7 as a premise, X-3 as a component.
        answer = json_of(self.root, "ask", "Satz", "--depth", "1")
        self.assertEqual(answer["roots"], ["S-7", "X-3"])
        ids = [node["id"] for node in answer["nodes"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids.count("S-1"), 1)
        self.assertEqual(node_of(answer, "S-1")["distance"], 1)
        self.assertEqual(
            sorted(edge["from"] for edge in answer["edges"] if edge["to"] == "S-1"),
            ["S-7", "X-3"],
        )

    def test_a_cycle_is_marked_and_never_followed_again(self):
        self.write_records(
            {
                "id": "C-1",
                "text": "Der erste Satz des Kreises.",
                "status": "proposed",
                "belege": [],
                "statement_links": [{"type": "derived_from", "target": "C-2"}],
                "derivation": "aus C-2",
            },
            {
                "id": "C-2",
                "text": "Der zweite Satz des Kreises.",
                "status": "proposed",
                "belege": [],
                "statement_links": [{"type": "derived_from", "target": "C-1"}],
                "derivation": "aus C-1",
            },
        )
        for words in (
            ("derivation", "C-1", "--depth", "50"),
            ("statement", "show", "C-1", "--depth", "50"),
            ("ask", "Kreises", "--depth", "50"),
        ):
            with self.subTest(words=words):
                answer = json_of(self.root, *words)
                self.assertEqual(sorted(node["id"] for node in answer["nodes"]), ["C-1", "C-2"])
                self.assertEqual(len(answer["edges"]), 2)
                self.assertTrue(all(edge["cycle"] for edge in answer["edges"]))
                self.assertTrue(all(node["cycle"] for node in answer["nodes"]))

    def test_ask_text_lists_the_linked_statements_after_the_hits(self):
        code, text = run_cli(self.root, "ask", "Normverletzung", "--depth", "1")
        self.assertEqual(code, 0)
        self.assertIn("Linked statements, up to 1 link steps from the hits:", text)
        self.assertLess(
            text.index("S-6 · attested · discussable"),
            text.index("\nS-4 · conjectured · discussable"),
        )
        code, plain = run_cli(self.root, "ask", "Normverletzung")
        self.assertNotIn("Linked statements", plain)

    # --- the Belege --------------------------------------------------------------

    def test_a_passage_beleg_carries_its_key_locator_pages_and_stored_verification(self):
        old = node_of(json_of(self.root, "statement", "show", "X-3"), "X-3")
        beleg = old["belege"][0]
        self.assertEqual(beleg["statement_id"], "X-3")
        self.assertEqual(beleg["position"], 0)
        self.assertEqual(beleg["shape"], "passage")
        self.assertEqual(beleg["locator"], "zot_old@5:9")
        self.assertEqual(beleg["work"], "Altwerk")
        self.assertEqual(beleg["printed_pages"], ["3"])
        self.assertEqual(beleg["doc_id"], "zot_old")
        self.assertEqual((beleg["text_start"], beleg["text_end"]), (5, 9))
        self.assertEqual(beleg["verified"], OLD["belege"][0]["verified"])
        self.assertFalse(beleg["trimmed"])
        _, text = run_cli(self.root, "statement", "show", "X-3")
        self.assertIn("Beleg: Altwerk · printed pages 3 · position 0", text)
        self.assertIn("recorded verification: {", text)

    def test_the_full_quote_follows_the_full_flag_in_json_too(self):
        brief = node_of(json_of(self.root, "statement", "show", "X-1"), "X-1")["belege"][0]
        self.assertTrue(brief["trimmed"])
        self.assertTrue(brief["quote"].endswith(" …"))
        self.assertNotIn("A" * 260, brief["quote"])
        self.assertIsNone(brief["verified"])
        shown = json_of(self.root, "statement", "show", "X-1", "--full")
        whole = node_of(shown, "X-1")["belege"][0]
        self.assertFalse(whole["trimmed"])
        self.assertEqual(whole["quote"], "A" * 260)
        # Trimming is output only: the loaded record keeps the quote whole.
        self.assertEqual(self.loaded().by_id["X-1"].record["belege"][0]["quote"], "A" * 260)

    def test_an_extraction_era_beleg_keeps_its_anchor_and_has_no_locator(self):
        beleg = node_of(json_of(self.root, "statement", "show", "X-2"), "X-2")["belege"][0]
        self.assertEqual(beleg["shape"], "extraction_era")
        self.assertIsNone(beleg["locator"])
        self.assertEqual(beleg["evidence_anchor"], "E13")
        self.assertEqual(beleg["source"], "pending_ingestion/anknuepfungspunkte.md")

    # --- the record ---------------------------------------------------------------

    def test_the_object_keeps_every_field_of_the_record(self):
        loaded = self.loaded()
        answer = presenter.Reader(loaded).answer([s.id for s in loaded.statements])
        for node in answer["nodes"]:
            record = loaded.by_id[node["id"]].record
            with self.subTest(statement_id=node["id"]):
                for key, value in record.items():
                    if key in presenter.NAMED_FIELDS:
                        continue
                    self.assertEqual(node["metadata"][key], value)
                self.assertEqual(node["text"], record["text"])
                self.assertEqual(node["note"], record.get("note"))

    def test_the_negative_findings_and_the_note_are_on_the_object(self):
        conjecture = node_of(json_of(self.root, "statement", "show", "S-4"), "S-4")
        self.assertEqual(conjecture["negative_findings"][0]["query"], "Konformität")
        self.assertNotIn("_home", conjecture["negative_findings"][0])
        noted = node_of(json_of(self.root, "statement", "show", "X-1"), "X-1")
        self.assertEqual(noted["note"], "cite()-verifiziert.")

    def test_reading_writes_nothing(self):
        before = {
            path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()
        }
        for words in (
            ("ask", "Sollwert", "--depth", "2"),
            ("statement", "show", "S-6", "--depth", "2"),
            ("derivation", "S-7"),
        ):
            run_cli(self.root, *words)
        after = {
            path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()
        }
        self.assertEqual(before, after)


@unittest.skipUnless(shutil.which(store.DOLT) is not None, f"no dolt binary at {store.DOLT}")
class SegmentationReadDoorTest(unittest.TestCase):
    """The stored draft reaches every read verb, and no read writes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        master = fixture_store.build(Path(cls.tmp.name) / "master")
        ids = Path(cls.tmp.name) / "ids.txt"
        ids.write_text("S-1\nS-5\n", encoding="utf-8")
        code, out = run_cli(master, "import-files", "--ids-file", str(ids), "--write")
        assert code == 0, out
        text = fixture_store.STATEMENTS[0]["text"]
        payload = Path(cls.tmp.name) / "payload.json"
        payload.write_text(
            json.dumps(segmentation_row("S-1", text, "SEG-1")["payload"], ensure_ascii=False),
            encoding="utf-8",
        )
        code, out = run_cli(
            master, "segmentations", "create", "S-1", str(payload), "--by", "agent", "--write"
        )
        assert code == 0, out
        cls.master = master

    def setUp(self):
        self.tmp_case = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_case.cleanup)
        self.root = Path(self.tmp_case.name) / "stores"
        shutil.copytree(self.master, self.root)

    def log_length(self) -> int:
        return len(store.dolt_rows(self.root, "SELECT `commit_hash` FROM `dolt_log`"))

    def test_ask_json_carries_the_stored_draft_with_resolved_terms(self):
        answer = json_of(self.root, "ask", "Sicherheit")
        first = node_of(answer, "S-1")
        shown = first["segmentation"]
        self.assertEqual(shown["id"], "SEG-1")
        self.assertEqual(shown["approval_state"], "draft")
        self.assertFalse(shown["stale"])
        self.assertEqual(shown["schema_version"], 1)
        self.assertEqual(shown["substatements"][0]["id"], "s1")
        resolved, bare = first["terms"]["occurrences"]
        self.assertEqual(
            (
                resolved["term_id"],
                resolved["label"],
                resolved["label_alt"],
                resolved["approval_state"],
            ),
            ("T-1", "Sicherheits-Sollwert", "security set point", "draft"),
        )
        self.assertFalse(bare["resolved"])
        self.assertEqual(
            [item["label"] for item in first["terms"]["indexed"]],
            ["Sicherheits-Sollwert", "benötigte Sicherheit"],
        )
        other = node_of(answer, "S-5")
        self.assertIsNone(other["segmentation"])

    def test_statement_show_and_derivation_depth_zero_agree_over_the_database(self):
        for statement_id in ("S-1", "S-5"):
            with self.subTest(statement_id=statement_id):
                self.assertEqual(
                    json_of(self.root, "statement", "show", statement_id),
                    json_of(self.root, "derivation", statement_id, "--depth", "0"),
                )

    def test_a_changed_wording_shows_the_draft_as_stale(self):
        store.dolt_act(
            self.root,
            store.update_sql(
                "statements",
                {"text": fixture_store.STATEMENTS[0]["text"] + " Neu."},
                {"id": "S-1"},
            ),
            "test: change statement wording",
        )
        node = node_of(json_of(self.root, "statement", "show", "S-1"), "S-1")
        self.assertTrue(node["segmentation"]["stale"])
        _, text = run_cli(self.root, "statement", "show", "S-1")
        self.assertIn("STALE — spans refer to an earlier wording", text)

    def test_the_beleg_position_is_the_stored_key(self):
        store.dolt_act(
            self.root,
            "UPDATE `belege` SET `position` = 4 WHERE `statement_id` = 'S-1';",
            "test: a Beleg left at position 4",
        )
        node = node_of(json_of(self.root, "statement", "show", "S-1"), "S-1")
        self.assertEqual(node["belege"][0]["position"], 4)

    def test_segmentations_show_keeps_the_row_and_adds_resolved_terms(self):
        shown = json_of(self.root, "segmentations", "show", "SEG-1")
        self.assertEqual(shown["payload"], segmentations.one(self.root, "SEG-1")["payload"])
        self.assertEqual(shown["approval_state"], "draft")
        self.assertFalse(shown["stale"])
        self.assertEqual(
            [
                (item["occurrence_id"], item["term_id"], item["label"], item["label_alt"])
                for item in shown["resolved_terms"]
            ],
            [
                ("t1", "T-1", "Sicherheits-Sollwert", "security set point"),
                ("t2", None, None, None),
            ],
        )
        code, text = run_cli(self.root, "segmentations", "show", "SEG-1")
        self.assertEqual(code, 0)
        self.assertIn("SEG-1 · draft · statement S-1", text)
        self.assertIn("resolved terms:", text)
        self.assertIn("t1 «Sicherheits-Sollwert»", text)
        self.assertIn("term T-1 Sicherheits-Sollwert / security set point", text)

    def test_reading_writes_nothing_to_the_database(self):
        before = self.log_length()
        rows_before = segmentations.rows(self.root)
        for words in (
            ("ask", "Sicherheit", "--json"),
            ("statement", "show", "S-1", "--depth", "2"),
            ("derivation", "S-1"),
            ("segmentations", "show", "SEG-1"),
        ):
            code, out = run_cli(self.root, *words)
            self.assertEqual(code, 0, out)
        self.assertEqual(self.log_length(), before)
        self.assertEqual(segmentations.rows(self.root), rows_before)
        status = store.dolt(self.root, ["status"]).stdout
        self.assertIn("nothing to commit", status)


if __name__ == "__main__":
    unittest.main()
