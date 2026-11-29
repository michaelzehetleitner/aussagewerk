"""Draft-only segmentation storage and segmentation/v1 validation."""

from __future__ import annotations

import argparse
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
from door import cli, import_files, segmentations, store  # noqa: E402


def span(text: str, needle: str, start_at: int = 0) -> dict:
    start = text.index(needle, start_at)
    return {"start": start, "end": start + len(needle), "text": needle}


def payload(text: str) -> dict:
    return {
        "coverage": {
            "substatements": "complete",
            "term_occurrences": "unstarted",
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
        "term_occurrences": [],
        "relations": [],
        "scalar_readings": [],
    }


def add_term(data: dict, text: str, item_id: str, needle: str, start_at: int = 0) -> None:
    data["coverage"]["term_occurrences"] = "partial"
    data["term_occurrences"].append(
        {
            "id": item_id,
            "label": needle,
            "spans": [span(text, needle, start_at)],
            "substatement_ids": ["s1"],
        }
    )


def add_relation(
    data: dict,
    text: str,
    item_id: str,
    relation_type: str,
    predicates: list[str],
    arguments: list[tuple[str, str]],
) -> None:
    data["coverage"]["relations"] = "partial"
    data["relations"].append(
        {
            "id": item_id,
            "relation_type": relation_type,
            "predicate_spans": [span(text, word) for word in predicates],
            "arguments": [{"role": role, "ref": ref} for role, ref in arguments],
            "substatement_ids": ["s1"],
        }
    )


def difficult_payloads() -> list[tuple[str, str, dict]]:
    """Ten invented statements exercising the trial's difficult shapes."""
    cases = []

    text = (
        "Der warme Regen allein reicht nicht aus, um den Garten zu erhalten; "
        "der Gärtner muss sich zusätzlich auch fleißig verhalten — nicht notwendigerweise "
        "im Sinne von Ordnung und Sauberkeit, wohl aber dadurch, dass er den Garten "
        "zuverlässig gegen hungrige Schnecken schützt."
    )
    data = payload(text)
    add_term(data, text, "t1", "der Gärtner")
    add_term(data, text, "t2", "den Garten")
    add_relation(data, text, "r1", "is_influenced_by", ["erhalten"], [("influencer", "r2"), ("affected", "t2")])
    add_relation(data, text, "r2", "is_influenced_by", ["schützt"], [("agent", "t1"), ("patient", "t2")])
    cases.append(("nested action", text, data))

    text = (
        "Für eine gute Ernte ist nicht nur die Bereitschaft zu säen notwendig, "
        "sondern auch die Bereitschaft zu warten und trotz Hagel die Geduld "
        "und Kraft zu haben, weiter zu gießen."
    )
    data = payload(text)
    add_term(data, text, "t1", "eine gute Ernte")
    add_term(data, text, "t2", "die Bereitschaft")
    add_relation(data, text, "r1", "is_influenced_by", ["notwendig"], [("affected", "t1"), ("influencer", "t2")])
    cases.append(("nested motivations", text, data))

    text = "Wenn sich ein Vereinsmitglied einem anderen Vereinsmitglied gegenüber unfreundlich verhält, kann es aus dem Gartenverein ausgeschlossen werden."
    data = payload(text)
    second_member = text.index("Vereinsmitglied", text.index("Vereinsmitglied") + 1)
    add_term(data, text, "t1", "Vereinsmitglied")
    add_term(data, text, "t2", "Vereinsmitglied", second_member)
    add_term(data, text, "t3", "dem Gartenverein")
    add_relation(data, text, "r1", "part_of", ["Vereinsmitglied"], [("member", "t1"), ("group", "t3")])
    data["substatements"][0]["logic"] = {
        "conditions": [{"id": "c1", "kind": "antecedent", "ref": "r1", "scope_ref": "s1"}]
    }
    cases.append(("condition and membership", text, data))

    text = "Eine Gärtnerin A kann eine Gärtnerin B als Mitglied eines Gartenvereins erleben, obwohl B sich selbst als Gast (Nicht-Mitglied) erlebt."
    data = payload(text)
    add_term(data, text, "t1", "Gärtnerin A")
    add_term(data, text, "t2", "Gärtnerin B")
    add_term(data, text, "t3", "Gartenvereins")
    add_relation(data, text, "r1", "part_of", ["Mitglied"], [("member", "t2"), ("group", "t3"), ("experiencer", "t1")])
    cases.append(("experienced membership", text, data))

    text = "The relationship between rainfall and pumpkin size is stronger among gardens of the northern village than among gardens of the southern village."
    data = payload(text)
    add_term(data, text, "t1", "rainfall")
    add_term(data, text, "t2", "pumpkin size")
    add_term(data, text, "t3", "gardens of the northern village")
    add_term(data, text, "t4", "gardens of the southern village")
    add_relation(data, text, "r1", "correlates_with", ["relationship"], [("associate", "t1"), ("associate", "t2")])
    add_relation(data, text, "r2", "correlates_with", ["stronger", "than"], [("comparand", "t3"), ("comparison_reference", "t4"), ("comparison_dimension", "r1")])
    cases.append(("group comparison", text, data))

    text = "The higher a garden’s soil moisture, the greater its yield of beans when a late frost threatens the young plants that cover its southern beds."
    data = payload(text)
    add_term(data, text, "t1", "soil moisture")
    add_term(data, text, "t2", "yield")
    add_relation(data, text, "r1", "correlates_with", ["higher", "greater"], [("associate", "t1"), ("associate", "t2")])
    data["coverage"]["scalar_readings"] = "partial"
    data["scalar_readings"].append({
        "id": "q1", "kind": "directional_association", "relation_ref": "r1",
        "predictor": {"ref": "t1", "direction": "higher"},
        "outcome": {"ref": "t2", "direction": "higher"},
        "functional_form": "unspecified",
    })
    cases.append(("scalar with condition", text, data))

    text = "Villagers who want gardens to be tidy wish to exclude certain weeds from access to beds that could crowd out their vegetables."
    data = payload(text)
    add_term(data, text, "t1", "Villagers")
    add_term(data, text, "t2", "gardens to be tidy")
    add_term(data, text, "t3", "certain weeds")
    add_relation(data, text, "r1", "is_influenced_by", ["want"], [("attitude_holder", "t1"), ("attitude_content", "t2")])
    add_relation(data, text, "r2", "is_influenced_by", ["exclude"], [("agent", "t1"), ("patient", "t3")])
    cases.append(("desire and exclusion", text, data))

    text = "Village customs can prescribe the sharing of seeds by gardeners with more seeds with gardeners who have fewer seeds."
    data = payload(text)
    add_term(data, text, "t1", "gardeners with more seeds")
    add_term(data, text, "t2", "seeds", text.index("seeds"))
    add_term(data, text, "t3", "gardeners who have fewer seeds")
    add_relation(data, text, "r1", "operationalises", ["sharing"], [("allocator", "t1"), ("resource", "t2"), ("recipient", "t3"), ("beneficiary", "t3")])
    cases.append(("resource allocation", text, data))

    text = "The stronger the expected drought in the valley, the smaller a gardener’s share of water given to the roses relative to the tomatoes."
    data = payload(text)
    add_term(data, text, "t1", "expected drought")
    add_term(data, text, "t2", "share of water")
    add_relation(data, text, "r1", "correlates_with", ["stronger", "smaller"], [("associate", "t1"), ("associate", "t2")])
    data["coverage"]["scalar_readings"] = "partial"
    data["scalar_readings"].append({
        "id": "q1", "kind": "directional_association", "relation_ref": "r1",
        "predictor": {"ref": "t1", "direction": "higher"},
        "outcome": {"ref": "t2", "direction": "lower"},
        "functional_form": "unspecified",
    })
    cases.append(("allocation comparison", text, data))

    text = "Je weiter das Beet vom Brunnen entfernt ist, desto weniger Wasser bekommt es ab."
    data = payload(text)
    add_term(data, text, "t1", "das Beet")
    add_term(data, text, "t2", "Wasser")
    add_relation(data, text, "r1", "correlates_with", ["Je weiter", "desto weniger"], [("associate", "t1"), ("associate", "t2")])
    data["coverage"]["scalar_readings"] = "complete"
    data["scalar_readings"].append({
        "id": "q1", "kind": "directional_association", "relation_ref": "r1",
        "predictor": {"ref": "t1", "direction": "higher"},
        "outcome": {"ref": "t2", "direction": "lower"},
        "functional_form": "unspecified",
    })
    cases.append(("je-mehr-desto", text, data))
    return cases


class PayloadValidationTest(unittest.TestCase):
    def test_ten_difficult_statement_shapes_validate(self):
        cases = difficult_payloads()
        self.assertEqual(len(cases), 10)
        for name, text, data in cases:
            with self.subTest(name=name):
                self.assertIs(segmentations.validate_payload(data, text), data)

    def test_predicate_spans_are_required_and_may_be_discontinuous(self):
        _, text, data = difficult_payloads()[-1]
        self.assertEqual(len(data["relations"][0]["predicate_spans"]), 2)
        broken = json.loads(json.dumps(data))
        del broken["relations"][0]["predicate_spans"]
        with self.assertRaisesRegex(store.StoreError, "missing predicate_spans"):
            segmentations.validate_payload(broken, text)

    def test_relation_sign_is_refused(self):
        _, text, data = difficult_payloads()[-1]
        data["relations"][0]["sign"] = "-"
        with self.assertRaisesRegex(store.StoreError, "unknown sign"):
            segmentations.validate_payload(data, text)

    def test_reconstruction_must_be_marked(self):
        text = "Unter Gärten des nördlichen Dorfes gilt die Beziehung."
        data = payload(text)
        data["substatements"][0]["text"] = "Die Gärten liegen im nördlichen Dorf."
        with self.assertRaisesRegex(store.StoreError, "verbatim text"):
            segmentations.validate_payload(data, text)
        data["substatements"][0]["text_kind"] = "reconstructed"
        segmentations.validate_payload(data, text)

    def test_complete_empty_differs_from_unstarted_and_both_validate(self):
        text = "Eine atomare Aussage."
        data = payload(text)
        data["coverage"]["scalar_readings"] = "complete"
        segmentations.validate_payload(data, text)
        data["coverage"]["relations"] = "unstarted"
        data["relations"] = [{"id": "r1"}]
        with self.assertRaisesRegex(store.StoreError, "must be empty"):
            segmentations.validate_payload(data, text)

    def test_partial_may_remain_empty_without_an_approximate_relation(self):
        text = "Die genaue Relationsfamilie bleibt offen."
        data = payload(text)
        data["coverage"]["relations"] = "partial"
        self.assertEqual(data["relations"], [])
        segmentations.validate_payload(data, text)


@unittest.skipUnless(shutil.which(store.DOLT) is not None, f"no dolt binary at {store.DOLT}")
class DraftDoorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        master = fixture_store.build(Path(cls.tmp.name) / "master")
        ids = Path(cls.tmp.name) / "ids.txt"
        ids.write_text("S-1\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli.main(["--store", str(master), "import-files", "--ids-file", str(ids), "--write"])
        assert code == 0
        cls.master = master

    def setUp(self):
        self.tmp_case = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_case.cleanup)
        self.root = Path(self.tmp_case.name) / "stores"
        shutil.copytree(self.master, self.root)
        self.payload_file = Path(self.tmp_case.name) / "payload.json"
        self.write_payload(payload(fixture_store.STATEMENTS[0]["text"]))

    def write_payload(self, data: dict) -> None:
        self.payload_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def command(self, *words: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.root), "segmentations", *words])
        return code, out.getvalue() + err.getvalue()

    def create(self) -> tuple[int, str]:
        return self.command(
            "create", "S-1", str(self.payload_file), "--by", "agent", "--origin", "test", "--write"
        )

    def test_create_update_show_and_list_stay_draft(self):
        code, _ = self.create()
        self.assertEqual(code, 0)
        changed = payload(fixture_store.STATEMENTS[0]["text"])
        changed["coverage"]["relations"] = "complete"
        self.write_payload(changed)
        code, _ = self.command("update", "SEG-1", str(self.payload_file), "--by", "mz", "--write")
        self.assertEqual(code, 0)
        code, shown = self.command("show", "SEG-1", "--json")
        self.assertEqual(code, 0)
        row = json.loads(shown)
        self.assertEqual(row["approval_state"], "draft")
        self.assertEqual(row["payload"]["coverage"]["relations"], "complete")
        self.assertFalse(row["stale"])
        code, listed = self.command("list", "--statement", "S-1", "--json")
        self.assertEqual(code, 0)
        self.assertEqual([item["id"] for item in json.loads(listed)], ["SEG-1"])

    def test_one_current_draft_is_a_door_rule_not_a_database_constraint(self):
        self.assertEqual(self.create()[0], 0)
        code, message = self.command("create", "S-1", str(self.payload_file), "--by", "agent")
        self.assertEqual(code, 1)
        self.assertIn("already has draft SEG-1", message)
        ddl = store.create_table_ddl(self.root, "segmentations")
        self.assertNotIn("UNIQUE KEY", ddl)

    def test_stale_show_refuses_update_and_explicit_rebase_starts_empty(self):
        self.assertEqual(self.create()[0], 0)
        new_text = fixture_store.STATEMENTS[0]["text"] + " Neu."
        store.dolt_act(
            self.root,
            store.update_sql("statements", {"text": new_text}, {"id": "S-1"}),
            "test: change statement wording",
        )
        code, shown = self.command("show", "SEG-1", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(shown)["stale"])
        code, message = self.command("update", "SEG-1", str(self.payload_file), "--by", "agent")
        self.assertEqual(code, 1)
        self.assertIn("use rebase", message)
        code, _ = self.command("rebase", "SEG-1", "--by", "agent", "--write")
        self.assertEqual(code, 0)
        row = segmentations.one(self.root, "SEG-1")
        self.assertEqual(row["payload"], segmentations.empty_payload())
        self.assertEqual(row["statement_text_hash"], segmentations.statement_hash(new_text))
        messages = [entry["message"] for entry in store.dolt_rows(
            self.root, "SELECT `message` FROM `dolt_log`", ("message",)
        )]
        self.assertTrue(any(message.startswith("segmentation draft rebase:") for message in messages))

    def test_dry_run_does_not_write(self):
        code, output = self.command("create", "S-1", str(self.payload_file), "--by", "agent")
        self.assertEqual(code, 0)
        self.assertIn("dry run", output)
        self.assertEqual(segmentations.rows(self.root), [])

    def test_first_write_migrates_an_existing_database_without_the_table(self):
        store.dolt_script(self.root, "DROP TABLE `segmentations`;\n")
        store.dolt(self.root, ["add", "-A"])
        store.dolt(self.root, ["commit", "-m", "test: database before segmentations"])
        self.assertNotIn("segmentations", store.tables_in_information_schema(self.root))
        code, _ = self.create()
        self.assertEqual(code, 0)
        self.assertIn("segmentations", store.tables_in_information_schema(self.root))
        messages = [entry["message"] for entry in store.dolt_rows(
            self.root, "SELECT `message` FROM `dolt_log`", ("message",)
        )]
        self.assertIn(store.SEGMENTATION_TABLE_COMMIT, messages)


if __name__ == "__main__":
    unittest.main()
