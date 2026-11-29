"""Tests for apply — a sitting's rulings reach the records (system/door/apply.py).

What is checked here is what L4 says an Apply must and must not do: the whole
file or none of it, each response landing where schema.json's ruling_map says,
Owner's note staying on its statement, every superseded wording kept, and no
second apply of one sitting.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
from door import apply as apply_module  # noqa: E402


def arguments(root: Path, rulings_file: str, **overrides) -> argparse.Namespace:
    values = {
        "store": root,
        "rulings_file": rulings_file,
        "write": False,
        "json": False,
        "accept_normalisation": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class ApplyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_sets.build(Path(self.tmp.name) / "stores")
        self.home = self.root / "inbox" / "inbox_K.jsonl"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # --- helpers ------------------------------------------------------------

    def apply(self, rulings: list, run: str = "run_01", **overrides):
        fixture_sets.write_rulings(self.root, run, rulings)
        args = arguments(self.root, f"rulings_{run}.jsonl", **overrides)
        out = io.StringIO()
        with redirect_stdout(out):
            code = apply_module.run(args)
        return code, out.getvalue()

    def records(self, path: Path | None = None) -> dict:
        path = path or self.home
        return {
            json.loads(line)["id"]: json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }

    # --- the ruling map -----------------------------------------------------

    def test_ja_attests(self):
        code, output = self.apply([{"id": "K-1", "response": "ja"}], write=True)
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["status"], "attested")
        self.assertEqual(record["ruling"]["response"], "ja")
        self.assertEqual(record["ruling"]["run"], "run_01")
        self.assertEqual(
            record["rulings_applied"],
            [{"run": "run_01", "response": "ja", "ts": "2026-09-01T09:00:00.000000Z"}],
        )

    def test_korrigieren_replaces_the_wording_and_keeps_the_old_one(self):
        was = self.records()["K-1"]["text"]
        code, output = self.apply(
            [
                {
                    "id": "K-1",
                    "response": "korrigieren",
                    "corrected_text": "Owner's eigene Fassung des Satzes.",
                }
            ],
            write=True,
        )
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["status"], "corrected")
        self.assertEqual(record["text"], "Owner's eigene Fassung des Satzes.")
        self.assertEqual(record["text_original"], was)
        self.assertEqual(record["earlier_wordings"][0]["text"], was)
        self.assertEqual(record["earlier_wordings"][0]["until_run"], "run_01")

    def test_fehler_a_rejects_and_names_the_sentence_as_the_repair(self):
        code, output = self.apply([{"id": "K-1", "response": "fehler_a"}], write=True)
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["status"], "rejected")
        self.assertEqual(record["repair"], "sentence")

    def test_fehler_b_rejects_and_names_the_beleg_as_the_repair(self):
        code, output = self.apply([{"id": "K-1", "response": "fehler_b"}], write=True)
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["status"], "rejected")
        self.assertEqual(record["repair"], "beleg")

    def test_verwerfen_rejects_without_naming_a_repair(self):
        code, output = self.apply(
            [
                {
                    "id": "K-1",
                    "response": "verwerfen",
                    "grund": "Durch eine bessere Aussage ersetzt.",
                }
            ],
            write=True,
        )
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["status"], "rejected")
        self.assertNotIn("repair", record)
        self.assertEqual(record["grund"], "Durch eine bessere Aussage ersetzt.")
        self.assertEqual(record["ruling"]["response"], "verwerfen")

    def test_verwerfen_without_a_grund_refuses_the_file(self):
        code, output = self.apply([{"id": "K-1", "response": "verwerfen"}], write=True)
        self.assertEqual(code, 1)
        self.assertIn("verwerfen without a grund", output)
        self.assertEqual(self.records()["K-1"]["status"], "proposed")
        self.assertNotIn("grund", self.records()["K-1"])

    def test_a_grund_of_nothing_but_whitespace_is_no_grund(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "verwerfen", "grund": "   "}], write=True
        )
        self.assertEqual(code, 1)
        self.assertIn("verwerfen without a grund", output)
        self.assertEqual(self.records()["K-1"]["status"], "proposed")

    def test_a_grund_on_a_park_is_stored_the_same_way(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "park", "grund": "Nur ein Beispiel."}], write=True
        )
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["status"], "parked")
        self.assertEqual(record["grund"], "Nur ein Beispiel.")

    def test_the_dry_run_shows_the_grund_of_the_rulings_that_carry_one(self):
        code, output = self.apply(
            [
                {"id": "K-1", "response": "verwerfen", "grund": "Überholt."},
                {"id": "K-4", "response": "ja"},
            ]
        )
        self.assertEqual(code, 0, output)
        self.assertIn("grund: Überholt.", output)
        self.assertIn("no repair — the rejection asserts no error", output)
        self.assertEqual(output.count("grund:"), 1)

    def test_the_responses_without_a_grund_are_unchanged(self):
        code, output = self.apply(
            [
                {"id": "K-1", "response": "fehler_a"},
                {"id": "K-4", "response": "ja"},
                {"id": "K-5", "response": "skip"},
            ],
            write=True,
        )
        self.assertEqual(code, 0, output)
        records = self.records()
        self.assertEqual(records["K-1"]["status"], "rejected")
        self.assertEqual(records["K-1"]["repair"], "sentence")
        self.assertNotIn("grund", records["K-1"])
        self.assertEqual(records["K-4"]["status"], "attested")
        self.assertNotIn("grund", records["K-4"])
        self.assertEqual(records["K-5"]["status"], "proposed")

    def test_park_parks_with_niedrig_or_with_mzs_own_relevance(self):
        code, _ = self.apply([{"id": "K-1", "response": "park"}], write=True)
        self.assertEqual(code, 0)
        self.assertEqual(self.records()["K-1"]["status"], "parked")
        self.assertEqual(self.records()["K-1"]["relevance"], "niedrig")
        code, _ = self.apply(
            [{"id": "K-4", "response": "park", "relevance_override": "mittel"}],
            run="run_02",
            write=True,
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.records()["K-4"]["relevance"], "mittel")

    def test_skip_stays_proposed_and_is_marked_seen(self):
        code, output = self.apply([{"id": "K-1", "response": "skip"}], write=True)
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["status"], "proposed")
        self.assertEqual(record["rulings_applied"][-1]["response"], "skip")
        self.assertNotIn("status_note", record)

    # --- Owner's note ----------------------------------------------------------

    def test_the_note_goes_onto_the_statement_it_was_left_on(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "ja", "note": "Sehr wichtig!!!"}], write=True
        )
        self.assertEqual(code, 0, output)
        record = self.records()["K-1"]
        self.assertEqual(record["mz_notes"], [
            {
                "run": "run_01",
                "ts": "2026-09-01T09:00:00.000000Z",
                "response": "ja",
                "note": "Sehr wichtig!!!",
            }
        ])
        self.assertIn("mz_notes", record["status_note"])
        self.assertEqual(list((self.root / "checks").glob("_notes_to_route_*")), [])

    def test_notes_from_two_sittings_stack_on_the_statement(self):
        self.apply([{"id": "K-1", "response": "skip", "note": "erste"}], write=True)
        self.apply(
            [{"id": "K-1", "response": "ja", "note": "zweite"}], run="run_02", write=True
        )
        notes = self.records()["K-1"]["mz_notes"]
        self.assertEqual([n["note"] for n in notes], ["erste", "zweite"])
        self.assertEqual([n["run"] for n in notes], ["run_01", "run_02"])

    # --- wordings across sittings -------------------------------------------

    def test_two_corrections_in_two_runs_keep_both_earlier_wordings(self):
        first = self.records()["K-1"]["text"]
        self.apply(
            [{"id": "K-1", "response": "korrigieren", "corrected_text": "Zweite Fassung."}],
            write=True,
        )
        second = self.records()["K-1"]["text"]
        self.apply(
            [{"id": "K-1", "response": "korrigieren", "corrected_text": "Dritte Fassung."}],
            run="run_02",
            write=True,
        )
        record = self.records()["K-1"]
        self.assertEqual(record["text"], "Dritte Fassung.")
        self.assertEqual(
            [entry["text"] for entry in record["earlier_wordings"]], [first, second]
        )
        self.assertEqual(
            [entry["until_run"] for entry in record["earlier_wordings"]],
            ["run_01", "run_02"],
        )
        # text_original keeps its old meaning: the FIRST wording, not the last
        self.assertEqual(record["text_original"], first)
        self.assertEqual(len(record["rulings_applied"]), 2)

    # --- the split of a multi-line correction --------------------------------

    def test_a_multi_line_correction_becomes_siblings_sharing_the_belege(self):
        code, output = self.apply(
            [
                {
                    "id": "K-1",
                    "response": "korrigieren",
                    "corrected_text": "Erster Satz.\nZweiter Satz.\nDritter Satz.",
                }
            ],
            write=True,
        )
        self.assertEqual(code, 0, output)
        records = self.records()
        self.assertEqual(records["K-1"]["text"], "Erster Satz.")
        self.assertEqual(records["K-1b"]["text"], "Zweiter Satz.")
        self.assertEqual(records["K-1c"]["text"], "Dritter Satz.")
        for rid in ("K-1b", "K-1c"):
            self.assertEqual(records[rid]["status"], "corrected")
            self.assertEqual(records[rid]["belege"], records["K-1"]["belege"])
            self.assertEqual(records[rid]["rulings_applied"], records["K-1"]["rulings_applied"])
            self.assertIn("Split aus K-1", records[rid]["origin"])

    def test_the_siblings_are_appended_and_the_order_of_the_file_is_kept(self):
        before = [
            json.loads(line)["id"]
            for line in self.home.read_text(encoding="utf-8").splitlines()
        ]
        self.apply(
            [{"id": "K-1", "response": "korrigieren", "corrected_text": "Eins.\nZwei."}],
            write=True,
        )
        after = [
            json.loads(line)["id"]
            for line in self.home.read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(after, before + ["K-1b"])

    # --- Owner's wording is not touched ----------------------------------------

    def test_whitespace_normalisation_is_done_and_logged(self):
        code, output = self.apply(
            [
                {
                    "id": "K-1",
                    "response": "korrigieren",
                    "corrected_text": "  Ein   Satz mit viel Luft.  ",
                }
            ],
            write=True,
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records()["K-1"]["text"], "Ein Satz mit viel Luft.")
        self.assertIn("normalised", output)

    def test_a_normalisation_beyond_whitespace_is_refused(self):
        def rewrite_a_word(text):
            return text.replace("Satz", "Saz"), ["ein Wort angefasst"]

        with mock.patch.object(apply_module, "normalise", rewrite_a_word):
            code, output = self.apply(
                [{"id": "K-1", "response": "korrigieren", "corrected_text": "Ein Satz."}],
                write=True,
            )
        self.assertEqual(code, 1)
        self.assertIn("more than whitespace", output)
        self.assertEqual(self.records()["K-1"]["status"], "proposed")

    def test_accept_normalisation_lets_it_through(self):
        def rewrite_a_word(text):
            return text.replace("Satz", "Saz"), ["ein Wort angefasst"]

        with mock.patch.object(apply_module, "normalise", rewrite_a_word):
            code, output = self.apply(
                [{"id": "K-1", "response": "korrigieren", "corrected_text": "Ein Satz."}],
                write=True,
                accept_normalisation=True,
            )
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records()["K-1"]["text"], "Ein Saz.")

    # --- the refusals -------------------------------------------------------

    def test_two_rulings_on_one_id_refuse_the_file(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "ja"}, {"id": "K-1", "response": "park"}], write=True
        )
        self.assertEqual(code, 1)
        self.assertIn("two rulings in one file", output)
        self.assertEqual(self.records()["K-1"]["status"], "proposed")

    def test_a_response_outside_the_rubric_refuses_the_file(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "ja"}, {"id": "K-4", "response": "vielleicht"}],
            write=True,
        )
        self.assertEqual(code, 1)
        self.assertIn("outside the rubric", output)
        self.assertEqual(self.records()["K-1"]["status"], "proposed")

    def test_a_judged_id_with_no_home_record_refuses_the_file(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "ja"}, {"id": "GONE-1", "response": "ja"}], write=True
        )
        self.assertEqual(code, 1)
        self.assertIn("no record in any home file", output)
        self.assertEqual(self.records()["K-1"]["status"], "proposed")

    def test_an_id_that_lives_only_in_a_draw_pool_refuses_the_file(self):
        code, output = self.apply([{"id": "K-99", "response": "ja"}], write=True)
        self.assertEqual(code, 1)
        self.assertIn("_draw_pool.jsonl", output)
        self.assertIn("belongs on the home record", output)

    def test_korrigieren_without_a_corrected_text_refuses_the_file(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "korrigieren", "corrected_text": None}], write=True
        )
        self.assertEqual(code, 1)
        self.assertIn("korrigieren without corrected_text", output)
        self.assertEqual(self.records()["K-1"]["status"], "proposed")

    def test_one_id_in_two_home_files_refuses_the_file(self):
        fixture_sets.add_duplicate_home(self.root, "K-1")
        code, output = self.apply([{"id": "K-1", "response": "ja"}], write=True)
        self.assertEqual(code, 1)
        self.assertIn("claimed by two home files", output)

    def test_a_second_apply_of_the_same_run_refuses_the_file(self):
        code, _ = self.apply([{"id": "K-1", "response": "ja"}], write=True)
        self.assertEqual(code, 0)
        args = arguments(self.root, "rulings_run_01.jsonl", write=True)
        out = io.StringIO()
        with redirect_stdout(out):
            code = apply_module.run(args)
        self.assertEqual(code, 1)
        self.assertIn("already applied", out.getvalue())
        self.assertEqual(len(self.records()["K-1"]["rulings_applied"]), 1)

    def test_an_unknown_sitting_is_named_with_the_ones_there_are(self):
        from door.store import StoreError

        with self.assertRaises(StoreError) as caught:
            apply_module.run(arguments(self.root, "rulings_nowhere.jsonl"))
        self.assertIn("sitting_01", str(caught.exception))

    # --- the write itself ---------------------------------------------------

    def test_the_dry_run_writes_nothing(self):
        before = self.home.read_bytes()
        code, output = self.apply([{"id": "K-1", "response": "ja"}])
        self.assertEqual(code, 0, output)
        self.assertIn("DRY RUN", output)
        self.assertEqual(self.home.read_bytes(), before)

    def test_every_untouched_line_comes_back_byte_for_byte(self):
        before = self.home.read_text(encoding="utf-8").splitlines()
        code, _ = self.apply([{"id": "K-1", "response": "ja"}], write=True)
        self.assertEqual(code, 0)
        after = self.home.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(after), len(before))
        for old, new in zip(before, after):
            if json.loads(old)["id"] == "K-1":
                self.assertNotEqual(old, new)
            else:
                self.assertEqual(old, new)

    def test_a_ruling_reaches_the_record_where_it_lies(self):
        code, _ = self.apply(
            [{"id": "K-1", "response": "ja"}, {"id": "R-1", "response": "park"}], write=True
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.records()["K-1"]["status"], "attested")
        other = self.records(self.root / "inbox" / "ingest_R.jsonl")
        self.assertEqual(other["R-1"]["status"], "parked")

    def test_the_integrity_checker_runs_after_the_write(self):
        code, output = self.apply([{"id": "K-1", "response": "ja"}], write=True)
        self.assertEqual(code, 0)
        self.assertIn("integrity: OK", output)

    def test_json_output_carries_the_plan(self):
        code, output = self.apply([{"id": "K-1", "response": "ja"}], json=True)
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["run"], "run_01")
        self.assertEqual(payload["records"], 1)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["changes"][0]["status_to"], "attested")

    def test_json_output_carries_the_refusals(self):
        code, output = self.apply(
            [{"id": "K-1", "response": "ja"}, {"id": "K-1", "response": "ja"}], json=True
        )
        self.assertEqual(code, 1)
        payload = json.loads(output)
        self.assertTrue(payload["refusals"])
        self.assertFalse(payload["written"])


if __name__ == "__main__":
    unittest.main()
