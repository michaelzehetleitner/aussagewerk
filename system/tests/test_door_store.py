"""Tests for the door's shared store access (system/door/store.py)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import store  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # --- home files ---------------------------------------------------------

    def test_candidate_home_files_skip_underscore_pools(self):
        names = [p.name for p in store.candidate_home_files(self.root)]
        self.assertIn("statements.jsonl", names)
        self.assertIn("inbox_X.jsonl", names)
        self.assertNotIn("_pool.jsonl", names)

    def test_homes_are_only_files_that_hold_statements(self):
        loaded = store.load_store(self.root)
        self.assertEqual(loaded.homes, ["statements.jsonl", "inbox/inbox_X.jsonl"])

    def test_pool_records_are_not_loaded_twice(self):
        loaded = store.load_store(self.root)
        self.assertEqual([s.home for s in loaded.statements if s.id == "X-1"],
                         ["inbox/inbox_X.jsonl"])
        self.assertEqual(loaded.duplicates, {})

    def test_home_file_name_is_relative_to_the_store_root(self):
        loaded = store.load_store(self.root)
        self.assertEqual(loaded.by_id["X-1"].home, "inbox/inbox_X.jsonl")
        self.assertEqual(loaded.by_id["S-1"].home, "statements.jsonl")

    def test_term_staging_file_holds_no_statements(self):
        loaded = store.load_store(self.root)
        self.assertNotIn("X-T-1", loaded.by_id)
        self.assertNotIn("inbox/inbox_X_terms.jsonl", loaded.homes)

    # --- duplicates ---------------------------------------------------------

    def test_duplicate_ids_across_home_files_are_reported(self):
        fixture_store.add_duplicate_home(self.root)
        loaded = store.load_store(self.root)
        self.assertIn("X-1", loaded.duplicates)
        self.assertEqual(
            sorted(loaded.duplicates["X-1"]),
            ["inbox/inbox_X.jsonl", "inbox/inbox_Y.jsonl"],
        )

    def test_require_unique_ids_refuses_a_split_id(self):
        fixture_store.add_duplicate_home(self.root)
        loaded = store.load_store(self.root)
        with self.assertRaises(store.StoreError) as caught:
            loaded.require_unique_ids()
        self.assertIn("X-1", str(caught.exception))

    def test_require_unique_ids_passes_on_a_clean_store(self):
        store.load_store(self.root).require_unique_ids()  # raises nothing

    # --- statuses -----------------------------------------------------------

    def test_statuses_come_from_the_schema_plus_conjectured(self):
        loaded = store.load_store(self.root)
        self.assertEqual(
            loaded.statuses,
            ["proposed", "attested", "corrected", "rejected", "parked", "conjectured"],
        )

    def test_discussable_set(self):
        self.assertEqual(
            store.DISCUSSABLE, {"proposed", "attested", "corrected", "conjectured"}
        )
        loaded = store.load_store(self.root)
        self.assertTrue(loaded.by_id["S-1"].discussable)   # attested
        self.assertTrue(loaded.by_id["S-4"].discussable)   # conjectured
        self.assertFalse(loaded.by_id["S-2"].discussable)  # parked
        self.assertFalse(loaded.by_id["S-3"].discussable)  # rejected

    def test_a_missing_schema_is_a_store_error(self):
        (self.root / "schema.json").unlink()
        with self.assertRaises(store.StoreError):
            store.load_store(self.root)

    # --- terms --------------------------------------------------------------

    def test_terms_load_from_the_index_and_from_staging(self):
        terms = store.load_terms(self.root)
        self.assertEqual(terms["T-1"]["label"], "Sicherheits-Sollwert")
        self.assertEqual(terms["T-1"]["label_alt"], "security set point")
        self.assertEqual(terms["X-T-1"]["label"], "Autonomieanspruch")
        self.assertEqual(terms["X-T-1"]["home"], "inbox/inbox_X_terms.jsonl")

    def test_staged_terms_can_be_left_out(self):
        terms = store.load_terms(self.root, include_staged=False)
        self.assertIn("T-1", terms)
        self.assertNotIn("X-T-1", terms)

    def test_term_labels_of_a_statement(self):
        loaded = store.load_store(self.root)
        self.assertEqual(
            loaded.term_labels(loaded.by_id["S-1"]),
            [("T-1", "Sicherheits-Sollwert"),
             ("T-1", "security set point"),
             ("T-2", "benötigte Sicherheit")],
        )

    # --- negative findings --------------------------------------------------

    def test_negative_findings_read_both_record_shapes(self):
        findings = store.load_negative_findings(self.root)
        self.assertEqual(len(findings), 3)
        self.assertEqual(
            {f.get("kind") or f.get("record_type") for f in findings}, {"negative_finding"}
        )

    def test_negative_findings_link_by_any_field_carrying_a_statement_id(self):
        loaded = store.load_store(self.root)
        self.assertEqual(len(loaded.negatives_by_statement["S-4"]), 1)   # "statement": "S-4"
        self.assertEqual(len(loaded.negatives_by_statement["S-1"]), 1)   # "statements": ["S-1"]
        self.assertNotIn("S-2", loaded.negatives_by_statement)

    def test_a_string_that_is_not_a_statement_id_links_nothing(self):
        loaded = store.load_store(self.root)
        # NF-TEST is the finding's own id, not a statement id: no key of its own.
        self.assertNotIn("NF-TEST", loaded.negatives_by_statement)
        linked = [f for group in loaded.negatives_by_statement.values() for f in group]
        self.assertNotIn("unlinked.md", [f.get("file") for f in linked])

    # --- rulings ------------------------------------------------------------

    def test_rulings_carry_their_sitting_and_their_order(self):
        rulings = store.load_rulings(self.root)
        self.assertEqual([r["id"] for r in rulings], ["X-1", "S-1", "GONE-1"])
        self.assertEqual({r["_run"] for r in rulings}, {"sitting_01"})
        self.assertEqual(rulings[0]["_file"], "checks/rulings_sitting_01.jsonl")
        self.assertEqual([r["_position"] for r in rulings], [1, 2, 3])

    def test_run_name_strips_the_prefix(self):
        self.assertEqual(store.run_name(Path("checks/rulings_batch_02.jsonl")), "batch_02")

    # --- reading and writing ------------------------------------------------

    def test_broken_json_in_a_home_file_is_a_store_error(self):
        path = self.root / "inbox" / "inbox_X.jsonl"
        path.write_text(path.read_text(encoding="utf-8") + "{not json}\n", encoding="utf-8")
        with self.assertRaises(store.StoreError):
            store.load_store(self.root)

    def test_lenient_reading_skips_a_broken_line(self):
        path = self.root / "registry" / "negative_findings.jsonl"
        path.write_text(path.read_text(encoding="utf-8") + "{not json}\n", encoding="utf-8")
        self.assertEqual(len(store.load_negative_findings(self.root)), 3)

    def test_write_atomic_replaces_the_file_and_leaves_no_temp(self):
        target = Path(self.tmp.name) / "scratch" / "out.jsonl"
        store.write_atomic(target, store.dump_jsonl([{"a": "ä"}]))
        self.assertEqual(target.read_text(encoding="utf-8"), '{"a": "ä"}\n')
        store.write_atomic(target, "zweite Fassung\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "zweite Fassung\n")
        self.assertEqual([p.name for p in target.parent.iterdir()], ["out.jsonl"])

    def test_no_command_here_writes_into_the_store(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        loaded = store.load_store(self.root)
        loaded.require_unique_ids()
        store.load_rulings(self.root)
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    # --- sorting ------------------------------------------------------------

    def test_ids_sort_by_number_not_by_string(self):
        ids = ["D-100", "D-9", "D-10", "H1-2", "H1-10", "S-1"]
        self.assertEqual(
            sorted(ids, key=store.id_sort_key),
            ["D-9", "D-10", "D-100", "H1-2", "H1-10", "S-1"],
        )

    def test_statuses_sort_in_reading_order_and_the_unforeseen_comes_last(self):
        statuses = ["rejected", "proposed", "attested", "zzz", "corrected", "conjectured", "parked"]
        self.assertEqual(
            sorted(statuses, key=store.status_sort_key),
            ["attested", "corrected", "conjectured", "proposed", "parked", "rejected", "zzz"],
        )

    def test_default_store_root_is_the_profiles(self):
        # test_door_profile.py holds the precedence; here the suite's own profile.
        import invented_profile

        self.assertEqual(store.default_store_root(), invented_profile.DATA / "aussagewerk")


if __name__ == "__main__":
    unittest.main()
