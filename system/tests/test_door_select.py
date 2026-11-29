"""Tests for select — the door draws the set Owner described (system/door/select.py).

What is checked here is what L4 says a Select must and must not do: it takes
the union of Owner's selectors, keeps every decided id out by itself, gives a
returning skip a wider window, checks every span against a string this run
did not produce, refuses the whole set on one failure, and writes nothing
until it is told to.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
from door import select  # noqa: E402
from door.store import StoreError, load_store  # noqa: E402


def arguments(root: Path, **overrides) -> argparse.Namespace:
    values = {
        "store": root,
        "run": "test_run",
        "calibration": False,
        "topic": None,
        "skipped": False,
        "latest": False,
        "file": None,
        "ids": None,
        "status": "proposed",
        "limit": 10,
        "seed": 1,
        "not_blind": False,
        "beleg_keys": "six",
        "write": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class SelectTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_sets.build(Path(self.tmp.name) / "stores")
        self.store = load_store(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # --- helpers ------------------------------------------------------------

    def run_select(self, door=None, **overrides):
        args = arguments(self.root, **overrides)
        out = io.StringIO()
        with redirect_stdout(out):
            code = select.run(args, door=door or fixture_sets.FakeDoor())
        return code, out.getvalue()

    def pool_ids(self, **overrides):
        args = arguments(self.root, **overrides)
        retired, skipped = select.ruled_ids(self.store)
        wanted, _ = select.described(
            self.store,
            topic=args.topic,
            skipped=args.skipped,
            latest=args.latest,
            home=args.file,
            ids=args.ids,
            skipped_ids=skipped,
            topic_all=getattr(args, "topic_all", False),
        )
        pool, kept_out = select.candidates(
            self.store, wanted, "proposed", retired, {}, set(args.ids or [])
        )
        return [row["statement"].id for row in pool], kept_out

    def pool_rows(self, **overrides):
        args = arguments(self.root, **overrides)
        retired, skipped = select.ruled_ids(self.store)
        wanted, _ = select.described(
            self.store,
            topic=args.topic,
            skipped=args.skipped,
            latest=args.latest,
            home=args.file,
            ids=args.ids,
            skipped_ids=skipped,
            topic_all=getattr(args, "topic_all", False),
        )
        pool, _ = select.candidates(
            self.store, wanted, "proposed", retired, {}, set(args.ids or [])
        )
        return {row["statement"].id: row for row in pool}

    # --- the selectors ------------------------------------------------------

    def test_topic_selects_by_sentence_and_by_term_label(self):
        ids, _ = self.pool_ids(topic=["Sicherheit"])
        self.assertIn("K-1", ids)  # the sentence says it
        self.assertIn("K-7", ids)  # only its term says it
        self.assertNotIn("K-2", ids)  # says Abhängigkeit, and is ruled besides

    def test_topic_words_must_all_occur_with_and(self):
        ids, _ = self.pool_ids(topic=["Sicherheit", "über"], topic_all=True)
        self.assertIn("K-1", ids)
        self.assertNotIn("K-7", ids)  # its term says Sicherheit, its sentence no über

    def test_topic_any_word_suffices_by_default(self):
        ids, _ = self.pool_ids(topic=["Sicherheit", "über"])
        self.assertIn("K-1", ids)
        self.assertIn("K-7", ids)  # its term says Sicherheit; über is not needed

    def test_skipped_selects_the_records_that_were_skipped(self):
        ids, _ = self.pool_ids(skipped=True)
        self.assertEqual(ids, ["K-3"])

    def test_latest_prefers_the_doors_ingest_naming(self):
        self.assertEqual(select.latest_home(self.store), "inbox/ingest_R.jsonl")
        ids, _ = self.pool_ids(latest=True)
        self.assertEqual(ids, ["R-1", "R-2"])

    def test_latest_without_an_ingestion_falls_back_to_mtime(self):
        fixture_sets.drop_ingest(self.root)
        newest = self.root / "inbox" / "inbox_Q.jsonl"
        os.utime(newest, (time.time() + 60, time.time() + 60))
        store = load_store(self.root)
        self.assertEqual(select.latest_home(store), "inbox/inbox_Q.jsonl")

    def test_file_selects_one_home_file_by_bare_name(self):
        ids, _ = self.pool_ids(file="inbox_Q.jsonl")
        self.assertEqual(ids, ["Q-1"])  # Q-2 and Q-3 have no Beleg that locates

    def test_ids_select_exactly_those_records(self):
        ids, _ = self.pool_ids(ids=["K-1", "K-5"])
        self.assertEqual(ids, ["K-1", "K-5"])

    def test_an_unknown_id_is_refused_rather_than_ignored(self):
        with self.assertRaises(StoreError) as caught:
            self.pool_ids(ids=["K-1", "NOPE-1"])
        self.assertIn("NOPE-1", str(caught.exception))

    def test_selectors_are_a_union(self):
        ids, _ = self.pool_ids(ids=["Q-1"], skipped=True)
        self.assertEqual(sorted(ids), ["K-3", "Q-1"])

    def test_no_selector_means_the_whole_served_status(self):
        ids, _ = self.pool_ids()
        self.assertIn("K-1", ids)
        self.assertIn("R-1", ids)
        self.assertNotIn("S-1", ids)  # attested, not in the served status

    # --- what stays out -----------------------------------------------------

    def test_a_ruled_id_is_excluded_without_anyone_listing_it(self):
        ids, kept_out = self.pool_ids(topic=["Abhängigkeit"])
        self.assertNotIn("K-2", ids)
        reasons = {entry["id"]: entry["reason"] for entry in kept_out}
        self.assertIn("already ruled: ja in sitting_01", reasons["K-2"])

    def test_naming_a_ruled_id_with_ids_serves_it_and_says_so(self):
        rows = self.pool_rows(ids=["K-2"])
        self.assertIn("K-2", rows)
        mark = rows["K-2"]["previously_ruled"]
        self.assertEqual(mark["response"], "ja")
        self.assertEqual(mark["run"], "sitting_01")
        self.assertEqual(
            mark["note"],
            "previously ruled: ja in sitting_01, served on explicit request",
        )

    def test_a_record_named_by_ids_is_unmarked_when_it_was_never_ruled(self):
        rows = self.pool_rows(ids=["K-1"])
        self.assertIsNone(rows["K-1"]["previously_ruled"])

    def test_a_ruled_id_named_by_another_selector_still_stays_out(self):
        rows = self.pool_rows(ids=["K-1"], topic=["Abhängigkeit"])
        self.assertNotIn("K-2", rows)  # the topic names it, --ids does not

    def test_naming_an_id_does_not_lift_the_status_filter(self):
        ids, kept_out = self.pool_ids(ids=["K-8"])
        self.assertEqual(ids, [])
        self.assertIn("status 'parked'", kept_out[0]["reason"])

    def test_the_explicit_request_is_marked_in_the_plan_and_on_the_screen(self):
        code, output = self.run_select(ids=["K-2"], write=True)
        self.assertEqual(code, 0, output)
        self.assertIn(
            "previously ruled: ja in sitting_01, served on explicit request", output
        )
        plan = json.loads(
            (self.root / "checks" / "_plan_test_run.json").read_text(encoding="utf-8")
        )
        self.assertEqual(plan["drawn"][0]["previously_ruled"]["response"], "ja")
        key = json.loads(
            (self.root / "checks" / "test_run_key.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertEqual(key["previously_ruled"]["run"], "sitting_01")

    def test_the_set_itself_says_nothing_about_the_earlier_ruling(self):
        code, _ = self.run_select(ids=["K-2"], write=True)
        self.assertEqual(code, 0)
        text = (self.root / "checks" / "task_test_run.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("previously_ruled", text)
        self.assertNotIn("sitting_01", text)

    def test_a_skipped_id_is_not_excluded(self):
        ids, _ = self.pool_ids(ids=["K-3"])
        self.assertEqual(ids, ["K-3"])

    def test_a_record_outside_the_served_status_is_named_not_dropped(self):
        ids, kept_out = self.pool_ids(ids=["K-8"])
        self.assertEqual(ids, [])
        self.assertIn("status 'parked'", kept_out[0]["reason"])

    def test_a_record_without_a_locatable_beleg_is_named_not_dropped(self):
        ids, kept_out = self.pool_ids(ids=["Q-2", "Q-3"])
        self.assertEqual(ids, [])
        reasons = {entry["id"]: entry["reason"] for entry in kept_out}
        self.assertIn("a note rather than an evidence register", reasons["Q-2"])
        self.assertIn("no Beleg on the record", reasons["Q-3"])

    def test_a_register_this_store_does_not_have_is_named(self):
        locator, why = select.through_register(
            self.root,
            {"evidence_anchor": "E09", "source": "evidence/gone.jsonl"},
            {},
        )
        self.assertIsNone(locator)
        self.assertIn("is not in this store", why)

    def test_an_anchor_is_only_resolved_in_the_register_the_beleg_names(self):
        locator, why = select.through_register(
            self.root,
            {"evidence_anchor": "E01", "source": "evidence/other.jsonl"},
            {},
        )
        self.assertIsNone(locator)  # E01 exists, but not in the file this Beleg names

    def test_a_beleg_resolves_through_the_register_it_names(self):
        ids, _ = self.pool_ids(ids=["Q-1"])
        self.assertEqual(ids, ["Q-1"])

    def test_a_derived_draw_pool_is_no_home_and_no_candidate(self):
        ids, _ = self.pool_ids()
        self.assertEqual(len([rid for rid in ids if rid == "K-1"]), 1)

    # --- the draw -----------------------------------------------------------

    def test_the_same_seed_draws_the_same_set(self):
        pool, _ = select.candidates(
            self.store, list(self.store.statements), "proposed", {}, {}
        )
        first = [row["statement"].id for row in select.draw(pool, 3, seed=7)]
        again = [row["statement"].id for row in select.draw(pool, 3, seed=7)]
        other = [row["statement"].id for row in select.draw(pool, 3, seed=8)]
        self.assertEqual(first, again)
        self.assertEqual(len(first), 3)
        self.assertNotEqual(first, other)

    def test_the_draw_spreads_over_the_confidence_strata(self):
        pool, _ = select.candidates(
            self.store, list(self.store.statements), "proposed", {}, {}
        )
        drawn = select.draw(pool, 3, seed=1)
        levels = {row["statement"].record.get("confidence") for row in drawn}
        self.assertEqual(levels, {"hoch", "mittel", "niedrig"})

    def test_a_pool_smaller_than_the_limit_is_taken_whole(self):
        pool, _ = select.candidates(self.store, list(self.store.statements), "proposed", {}, {})
        drawn = select.draw(pool, 500, seed=1)
        self.assertEqual(len(drawn), len(pool))

    # --- the fetch and its check -------------------------------------------

    def test_a_set_that_verifies_is_written_with_write(self):
        code, output = self.run_select(topic=["Sicherheit"], limit=2, write=True)
        self.assertEqual(code, 0, output)
        task = self.root / "checks" / "task_test_run.jsonl"
        self.assertTrue(task.exists())
        self.assertTrue((self.root / "checks" / "test_run_key.jsonl").exists())
        self.assertTrue((self.root / "checks" / "_plan_test_run.json").exists())

    def test_the_dry_run_writes_nothing(self):
        code, output = self.run_select(topic=["Sicherheit"], limit=2)
        self.assertEqual(code, 0, output)
        self.assertIn("DRY RUN", output)
        self.assertEqual(list((self.root / "checks").glob("task_*")), [])
        self.assertEqual(list((self.root / "checks").glob("_plan_*")), [])

    def test_a_span_that_is_not_the_recorded_quote_refuses_the_whole_set(self):
        rows = []
        path = self.root / "inbox" / "inbox_K.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record["id"] == "K-1":
                record["belege"][0]["quote"] = "Ein Satz, der so nicht im Dokument steht."
            rows.append(record)
        path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
        )
        code, output = self.run_select(ids=["K-1", "K-5"], limit=2, write=True)
        self.assertEqual(code, 1)
        self.assertIn("the span is not the recorded quote", output)
        self.assertIn("refused whole", output)
        self.assertFalse((self.root / "checks" / "task_test_run.jsonl").exists())

    def test_printed_pages_that_disagree_refuse_the_set(self):
        door = fixture_sets.FakeDoor(printed_pages=["999"])
        code, output = self.run_select(door=door, ids=["K-1"], write=True)
        self.assertEqual(code, 1)
        self.assertIn("printed pages", output)
        self.assertFalse((self.root / "checks" / "task_test_run.jsonl").exists())

    def test_a_cite_that_does_not_verify_refuses_the_set(self):
        door = fixture_sets.FakeDoor(status="unverified")
        code, output = self.run_select(door=door, ids=["K-1"], write=True)
        self.assertEqual(code, 1)
        self.assertIn("not 'verified'", output)

    def test_a_locator_that_is_not_exact_refuses_the_set(self):
        door = fixture_sets.FakeDoor(exact=False)
        code, output = self.run_select(door=door, ids=["K-1"], write=True)
        self.assertEqual(code, 1)
        self.assertIn("exact locators", output)

    def test_a_locator_on_other_offsets_refuses_the_set(self):
        door = fixture_sets.FakeDoor(locator_start=1, locator_end=2)
        code, output = self.run_select(door=door, ids=["K-1"], write=True)
        self.assertEqual(code, 1)
        self.assertIn("cite locates the quote at", output)

    def test_an_ocr_route_carries_the_badge(self):
        code, output = self.run_select(ids=["K-4"], write=True)
        self.assertEqual(code, 0, output)
        rows = [
            json.loads(line)
            for line in (self.root / "checks" / "task_test_run.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        self.assertEqual(rows[0]["belege"][0]["badges"], ["ocr"])

    def test_a_native_route_carries_no_badge(self):
        code, _ = self.run_select(ids=["K-1"], write=True)
        self.assertEqual(code, 0)
        row = json.loads(
            (self.root / "checks" / "task_test_run.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertEqual(row["belege"][0]["badges"], [])

    def test_a_returning_skip_gets_twice_the_window(self):
        door = fixture_sets.FakeDoor()
        code, _ = self.run_select(door=door, ids=["K-1", "K-3"], write=True)
        self.assertEqual(code, 0)
        windows = [call[1]["context_chars"] for call in door.calls if call[0] == "read"]
        self.assertIn(select.CONTEXT_CHARS, windows)
        self.assertIn(select.CONTEXT_CHARS * select.SKIP_CONTEXT_FACTOR, windows)

    def test_the_trace_id_comes_from_the_belegwerk_and_is_recorded(self):
        door = fixture_sets.FakeDoor(trace="20260901-abcdef")
        code, _ = self.run_select(door=door, ids=["K-1"], write=True)
        self.assertEqual(code, 0)
        plan = json.loads((self.root / "checks" / "_plan_test_run.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["trace_id"], "20260901-abcdef")
        self.assertEqual(door.calls[0][0], "instructions")

    # --- the shape of what is written ---------------------------------------

    def test_the_set_carries_the_nine_record_keys_and_six_beleg_keys_by_default(self):
        code, _ = self.run_select(ids=["K-1", "Q-1"], write=True)
        self.assertEqual(code, 0)
        rows = [
            json.loads(line)
            for line in (self.root / "checks" / "task_test_run.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(
                list(row),
                "id text text_lang belege frage merge_candidate relevance topic provenance".split(),
            )
            for beleg in row["belege"]:
                # exactly what the annotator's task_file.py checks for
                self.assertEqual(
                    list(beleg),
                    [
                        "pre_context",
                        "span",
                        "post_context",
                        "work",
                        "printed_pages",
                        "badges",
                    ],
                )

    def test_beleg_keys_nine_adds_the_contracts_three_and_nothing_else(self):
        code, _ = self.run_select(ids=["K-1"], beleg_keys="nine", write=True)
        self.assertEqual(code, 0)
        row = json.loads(
            (self.root / "checks" / "task_test_run.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        beleg = row["belege"][0]
        self.assertEqual(
            list(beleg),
            [
                "pre_context",
                "span",
                "post_context",
                "work",
                "printed_pages",
                "badges",
                "paper_id",
                "pdf_page",
                "geometry",
            ],
        )
        self.assertIsNone(beleg["paper_id"])
        self.assertEqual(beleg["pdf_page"], 4)  # doc_one sits on page index 3
        self.assertIsNone(beleg["geometry"])

    def test_the_shape_is_recorded_in_the_plan(self):
        code, _ = self.run_select(ids=["K-1"], write=True)
        self.assertEqual(code, 0)
        plan = json.loads(
            (self.root / "checks" / "_plan_test_run.json").read_text(encoding="utf-8")
        )
        self.assertEqual(plan["beleg_keys"], "six")

    def test_an_unknown_shape_is_refused(self):
        with self.assertRaises(StoreError):
            self.run_select(ids=["K-1"], beleg_keys="seven")

    def test_the_blind_check_fails_closed_on_a_key_of_the_other_shape(self):
        row = {
            "statement": self.store.by_id["K-1"],
            "locators": [],
            "refused": [],
            "previously_ruled": None,
        }
        belege = {
            "K-1": [
                {
                    "pre_context": "",
                    "span": "",
                    "post_context": "",
                    "work": "",
                    "printed_pages": [],
                    "badges": [],
                    "pdf_page": 4,
                }
            ]
        }
        with self.assertRaises(StoreError) as caught:
            select.build_set([row], belege, "test_run", None, True, "six")
        self.assertIn("pdf_page", str(caught.exception))

    def test_a_blind_set_says_nothing_about_confidence_or_origin(self):
        code, _ = self.run_select(ids=["K-1"], write=True)
        self.assertEqual(code, 0)
        text = (self.root / "checks" / "task_test_run.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("confidence", text)
        self.assertNotIn("fixture K-1", text)  # the origin
        row = json.loads(text.splitlines()[0])
        self.assertEqual(row["provenance"], "aussagewerk select test_run")

    def test_not_blind_puts_origin_and_confidence_into_the_provenance(self):
        code, _ = self.run_select(ids=["K-1"], not_blind=True, write=True)
        self.assertEqual(code, 0)
        row = json.loads(
            (self.root / "checks" / "task_test_run.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertIn("fixture K-1", row["provenance"])
        self.assertIn("hoch", row["provenance"])
        key = json.loads(
            (self.root / "checks" / "test_run_key.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertFalse(key["blind"])

    def test_the_key_file_holds_the_scoring_half(self):
        code, _ = self.run_select(ids=["K-1"], write=True)
        self.assertEqual(code, 0)
        key = json.loads(
            (self.root / "checks" / "test_run_key.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertEqual(key["id"], "K-1")
        self.assertEqual(key["confidence"], "hoch")
        self.assertEqual(key["home"], "inbox/inbox_K.jsonl")
        self.assertEqual(key["origin"], "fixture K-1")
        self.assertTrue(key["blind"])

    def test_the_topic_words_travel_with_the_set(self):
        code, _ = self.run_select(topic=["Sicherheit"], ids=["K-1"], limit=1, write=True)
        self.assertEqual(code, 0)
        row = json.loads(
            (self.root / "checks" / "task_test_run.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertEqual(row["topic"], "Sicherheit")

    def test_the_plan_records_the_draw_the_seed_and_what_was_kept_out(self):
        code, _ = self.run_select(seed=42, write=True)
        self.assertEqual(code, 0)
        plan = json.loads((self.root / "checks" / "_plan_test_run.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["seed"], 42)
        self.assertEqual(plan["run"], "test_run")
        self.assertTrue(plan["blind"])
        # nine servable records: K-2 is ruled, K-8 is parked, Q-2 and Q-3
        # carry no Beleg that locates
        self.assertEqual(len(plan["drawn"]), 9)
        kept_out = {entry["id"] for entry in plan["kept_out"]}
        self.assertIn("K-2", kept_out)
        self.assertIn("Q-3", kept_out)

    def test_an_existing_set_for_that_run_is_refused(self):
        code, _ = self.run_select(ids=["K-1"], write=True)
        self.assertEqual(code, 0)
        with self.assertRaises(StoreError) as caught:
            self.run_select(ids=["K-5"], write=True)
        self.assertIn("served once", str(caught.exception))

    def test_a_run_name_that_is_not_a_file_name_is_refused(self):
        with self.assertRaises(StoreError):
            self.run_select(run="../escape", ids=["K-1"])

    # --- naming the sitting when Owner leaves --run out -------------------------

    def stub_checks_file(self, name: str, kind: str = "task") -> None:
        """An empty task_<name>.jsonl or rulings_<name>.jsonl — only the name matters."""
        (self.root / "checks" / f"{kind}_{name}.jsonl").write_text("", encoding="utf-8")

    def test_sitting_names_from_files_reads_task_and_rulings_prefixes(self):
        self.stub_checks_file("batch_02", kind="task")
        self.stub_checks_file("batch_03", kind="task")
        self.stub_checks_file("batch_02", kind="rulings")
        # fixture_sets.build already lays down checks/rulings_sitting_01.jsonl
        self.assertEqual(
            select.sitting_names_from_files(self.root),
            {"sitting_01", "batch_02", "batch_03"},
        )

    def test_sitting_names_from_files_is_empty_without_a_checks_directory(self):
        empty = Path(self.tmp.name) / "no_checks_here"
        self.assertEqual(select.sitting_names_from_files(empty), set())

    def test_existing_sitting_names_is_the_file_scan_alone_without_a_database(self):
        self.stub_checks_file("batch_04", kind="task")
        self.assertEqual(
            select.existing_sitting_names(self.root),
            select.sitting_names_from_files(self.root),
        )
        self.assertIn("batch_04", select.existing_sitting_names(self.root))

    def test_without_run_the_next_batch_is_named_from_the_files_under_checks(self):
        for name in ("batch_02", "batch_03", "batch_04"):
            self.stub_checks_file(name, kind="task")
        code, output = self.run_select(run=None, ids=["K-1"])
        self.assertEqual(code, 0, output)
        self.assertIn("select batch_05", output)

    def test_without_run_and_no_batch_yet_starts_at_01(self):
        code, output = self.run_select(run=None, ids=["K-1"])
        self.assertEqual(code, 0, output)
        self.assertIn("select batch_01", output)

    def test_the_calibration_flag_names_the_next_calibration_instead(self):
        self.stub_checks_file("calibration_01", kind="task")
        self.stub_checks_file("batch_09", kind="task")  # a batch number must not leak in
        code, output = self.run_select(run=None, calibration=True, ids=["K-1"])
        self.assertEqual(code, 0, output)
        self.assertIn("select calibration_02", output)

    def test_explicit_run_bypasses_the_naming_even_with_a_higher_number_present(self):
        self.stub_checks_file("batch_09", kind="task")
        code, output = self.run_select(run="batch_01", ids=["K-1"])
        self.assertEqual(code, 0, output)
        self.assertIn("select batch_01", output)

    def test_the_auto_chosen_name_is_written_into_the_plan_and_the_file_names(self):
        self.stub_checks_file("batch_04", kind="task")
        code, output = self.run_select(run=None, ids=["K-1"], write=True)
        self.assertEqual(code, 0, output)
        self.assertTrue((self.root / "checks" / "task_batch_05.jsonl").exists())
        plan = json.loads(
            (self.root / "checks" / "_plan_batch_05.json").read_text(encoding="utf-8")
        )
        self.assertEqual(plan["run"], "batch_05")

    def test_no_record_changes(self):
        before = (self.root / "inbox" / "inbox_K.jsonl").read_bytes()
        code, _ = self.run_select(write=True)
        self.assertEqual(code, 0)
        self.assertEqual((self.root / "inbox" / "inbox_K.jsonl").read_bytes(), before)


class NextSittingNameTest(unittest.TestCase):
    """next_sitting_name in isolation — a fake list of names, no store at all."""

    def test_starts_at_01_when_nothing_exists(self):
        self.assertEqual(select.next_sitting_name(set(), "batch"), "batch_01")

    def test_follows_the_highest_number(self):
        names = {"batch_02", "batch_03", "batch_04"}
        self.assertEqual(select.next_sitting_name(names, "batch"), "batch_05")

    def test_a_gap_does_not_reuse_the_missing_number(self):
        names = {"batch_02", "batch_05"}
        self.assertEqual(select.next_sitting_name(names, "batch"), "batch_06")

    def test_another_prefix_does_not_count(self):
        names = {"batch_09", "calibration_01"}
        self.assertEqual(select.next_sitting_name(names, "batch"), "batch_10")
        self.assertEqual(select.next_sitting_name(names, "calibration"), "calibration_02")

    def test_an_unnumbered_name_does_not_count(self):
        names = {"test_run", "probe", "batch_no_number"}
        self.assertEqual(select.next_sitting_name(names, "batch"), "batch_01")

    def test_a_list_works_as_well_as_a_set(self):
        self.assertEqual(select.next_sitting_name(["batch_01", "batch_01"], "batch"), "batch_02")


if __name__ == "__main__":
    unittest.main()
