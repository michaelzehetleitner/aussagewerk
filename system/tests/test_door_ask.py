"""Tests for the read side (system/door/ask.py) and its command line."""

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
from door import ask, cli, store  # noqa: E402


def run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(argv)
    return code, out.getvalue()


class AskTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")
        self.store = store.load_store(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def ids(self, *args, **kwargs) -> list[str]:
        return [s.id for s in ask.select(self.store, *args, **kwargs)]

    # --- selection ----------------------------------------------------------

    def test_default_is_the_discussable_set(self):
        found = self.ids(["sollwert"])
        self.assertIn("S-1", found)     # attested
        self.assertNotIn("S-3", found)  # rejected, kept but out

    def test_all_adds_parked_and_rejected(self):
        found = self.ids(["sollwert"], show_all=True)
        self.assertIn("S-3", found)

    def test_every_word_must_occur(self):
        self.assertEqual(self.ids(["sicherheit", "ausmaß"]), ["S-1"])
        self.assertEqual(self.ids(["sicherheit", "gibtesnicht"]), [])

    def test_matching_is_case_insensitive_and_by_substring(self):
        self.assertIn("S-1", self.ids(["SICHERHEITS-SOLLWERT"]))
        self.assertIn("S-1", self.ids(["sollwert"]))

    def test_a_word_matches_through_a_term_label(self):
        # S-5's sentence does not contain the word; its term T-1 carries it.
        self.assertNotIn("sicherheits-sollwert", self.store.by_id["S-5"].text.casefold())
        self.assertIn("S-5", self.ids(["Sicherheits-Sollwert"]))

    def test_a_word_matches_through_the_other_language_label(self):
        self.assertEqual(sorted(self.ids(["security set point"])), ["S-1", "S-5"])

    def test_status_filter_overrides_the_discussable_default(self):
        self.assertEqual(self.ids([], status="parked"), ["S-2"])
        self.assertEqual(self.ids([], status="conjectured"), ["S-4"])

    def test_an_unknown_status_is_refused_with_the_vocabulary(self):
        with self.assertRaises(store.StoreError) as caught:
            self.ids([], status="erfunden")
        self.assertIn("proposed", str(caught.exception))

    def test_file_filter_takes_a_bare_name_or_a_store_relative_path(self):
        self.assertEqual(self.ids([], home="inbox_X.jsonl"), ["X-1", "X-2"])
        self.assertEqual(self.ids([], home="inbox/inbox_X.jsonl"), ["X-1", "X-2"])

    def test_an_unknown_file_is_refused_with_the_home_files(self):
        with self.assertRaises(store.StoreError) as caught:
            self.ids([], home="inbox_Z.jsonl")
        self.assertIn("statements.jsonl", str(caught.exception))

    def test_limit_stops_the_list(self):
        self.assertEqual(len(self.ids([], limit=2)), 2)

    def test_reading_order_is_attested_corrected_conjectured_proposed(self):
        found = self.ids([], show_all=True)
        self.assertEqual(
            found, ["S-1", "S-4", "S-5", "X-1", "X-2", "S-2", "S-3"]
        )

    # --- --quotes -----------------------------------------------------------

    def test_beleg_quotes_are_out_of_the_haystack_by_default(self):
        # X-1's Beleg quote is a long run of A; its sentence carries no such run.
        self.assertEqual(self.ids(["AAAA"]), [])

    def test_quotes_searches_the_beleg_quotes_too(self):
        self.assertEqual(self.ids(["AAAA"], quotes=True), ["X-1"])

    def test_quotes_still_needs_every_word(self):
        self.assertEqual(self.ids(["AAAA", "gibtesnicht"], quotes=True), [])

    def test_a_quote_only_hit_is_recognised_as_one(self):
        self.assertTrue(
            ask.matched_only_in_quote(self.store, self.store.by_id["X-1"], ["AAAA"])
        )

    def test_a_hit_in_the_sentence_is_not_a_quote_only_hit(self):
        self.assertIn("X-1", self.ids(["Autonomieanspruch"], quotes=True))
        self.assertFalse(
            ask.matched_only_in_quote(
                self.store, self.store.by_id["X-1"], ["Autonomieanspruch"]
            )
        )

    def test_a_beleg_without_a_quote_adds_nothing(self):
        # X-2 is an extraction-era Beleg: source and anchor, no quote.
        self.assertEqual(
            ask.haystack(self.store, self.store.by_id["X-2"], quotes=True),
            ask.haystack(self.store, self.store.by_id["X-2"]),
        )

    def test_cli_marks_a_quote_only_hit(self):
        code, out = run_cli(["--store", str(self.root), "ask", "AAAA", "--quotes"])
        self.assertEqual(code, 0)
        self.assertIn("X-1 · proposed · discussable · matched in Beleg quote", out)
        self.assertIn("matched only in a Beleg quote", out)

    def test_cli_does_not_mark_a_hit_found_in_the_sentence(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "Autonomieanspruch", "--quotes"]
        )
        self.assertEqual(code, 0)
        self.assertNotIn("matched in Beleg quote", out)

    def test_cli_without_quotes_finds_nothing_in_a_quote(self):
        code, out = run_cli(["--store", str(self.root), "ask", "AAAA"])
        self.assertEqual(code, 0)
        self.assertIn("no statements match", out)

    def test_json_carries_the_mark_only_when_quotes_was_asked_for(self):
        _, plain = run_cli(["--store", str(self.root), "ask", "Sollwert", "--json"])
        self.assertNotIn("matched_only_in_quote", json.loads(plain))
        _, asked = run_cli(["--store", str(self.root), "ask", "AAAA", "--quotes", "--json"])
        payload = json.loads(asked)
        self.assertEqual(payload["roots"], ["X-1"])
        self.assertEqual(payload["matched_only_in_quote"], ["X-1"])
        _, both = run_cli(
            ["--store", str(self.root), "ask", "Autonomieanspruch", "--quotes", "--json"]
        )
        self.assertEqual(json.loads(both)["matched_only_in_quote"], [])

    # --- rendering ----------------------------------------------------------

    def test_a_long_quote_is_trimmed_and_the_trim_is_marked(self):
        lines = ask.render(self.store, self.store.by_id["X-1"], full=False)
        body = "\n".join(lines)
        self.assertIn("…", body)
        self.assertNotIn("A" * 260, body)

    def test_full_prints_the_quote_whole(self):
        body = "\n".join(ask.render(self.store, self.store.by_id["X-1"], full=True))
        self.assertIn("A" * 260, body)

    def test_an_extraction_era_beleg_shows_its_source_path(self):
        body = "\n".join(ask.render(self.store, self.store.by_id["X-2"], full=False))
        self.assertIn("source: pending_ingestion/anknuepfungspunkte.md (E13)", body)
        self.assertIn("printed pages 709", body)

    def test_a_statement_out_of_the_discussable_set_says_so(self):
        body = "\n".join(ask.render(self.store, self.store.by_id["S-2"], full=False))
        self.assertIn("kept, out of the discussable set", body)

    def test_the_home_file_and_the_notes_are_shown(self):
        body = "\n".join(ask.render(self.store, self.store.by_id["S-1"], full=False))
        self.assertIn("home: statements.jsonl", body)
        self.assertIn("Invented owner review: accepted.", body)

    def test_the_grund_of_a_ruling_is_shown_on_the_statement(self):
        statement = self.store.by_id["S-3"]
        statement.record["grund"] = "Von einer besseren Aussage abgelöst."
        body = "\n".join(ask.render(self.store, statement, full=False))
        self.assertIn("grund: Von einer besseren Aussage abgelöst.", body)

    def test_a_statement_without_a_grund_shows_no_such_line(self):
        body = "\n".join(ask.render(self.store, self.store.by_id["S-1"], full=False))
        self.assertNotIn("grund", body)

    def test_a_linked_negative_finding_is_shown(self):
        body = "\n".join(ask.render(self.store, self.store.by_id["S-4"], full=False))
        self.assertIn("negative finding:", body)
        self.assertIn("Konformität", body)

    def test_wording_is_never_altered(self):
        body = "\n".join(ask.render(self.store, self.store.by_id["S-1"], full=True))
        self.assertIn(self.store.by_id["S-1"].text, body)

    def test_missing_printed_pages_are_named_as_missing(self):
        self.assertEqual(ask.pages({"printed_pages": []}), "none recorded")
        self.assertEqual(ask.pages({"printed_pages": ["1", 2]}), "1, 2")

    # --- derived statements  ----------------------------------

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

    def with_derived(self, record: dict | None = None):
        """The fixture store plus one derived statement, loaded again."""
        path = self.root / "inbox" / "inbox_D.jsonl"
        path.write_text(
            json.dumps(record or self.DERIVED, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        self.store = store.load_store(self.root)
        return self.store

    def test_a_derived_statement_names_what_it_was_derived_from_in_order(self):
        loaded = self.with_derived()
        body = "\n".join(ask.render(loaded, loaded.by_id["S-6"], full=False))
        self.assertIn("abgeleitet aus: S-4, S-1", body)
        self.assertIn("Ableitung: Aus S-4 folgt mit S-1 der Satz.", body)
        self.assertIn("no Beleg of its own: the evidence is the statements above", body)
        self.assertNotIn("no_support_found", body)

    def test_a_premise_shows_what_was_derived_from_it(self):
        loaded = self.with_derived()
        body = "\n".join(ask.render(loaded, loaded.by_id["S-1"], full=False))
        self.assertIn("daraus abgeleitet: S-6", body)
        self.assertIn("Kette: 2 weitere Aussagen hängen über Verbindungen mit S-1 zusammen", body)
        # and the premise itself is untouched: nothing was written onto it
        self.assertNotIn("statement_links", loaded.by_id["S-1"].record)

    def test_a_statement_nothing_was_derived_from_shows_no_such_line(self):
        loaded = self.with_derived()
        body = "\n".join(ask.render(loaded, loaded.by_id["S-5"], full=False))
        self.assertNotIn("daraus abgeleitet", body)
        self.assertNotIn("abgeleitet aus", body)
        self.assertNotIn("Kette", body)

    def test_a_premise_shows_every_statement_derived_from_it_in_id_order(self):
        second = dict(
            self.DERIVED,
            id="S-7",
            text="Ein zweiter abgeleiteter Satz.",
            statement_links=[
                {"type": "derived_from", "target": "S-1"},
                {"type": "derived_from", "target": "S-5"},
            ],
        )
        path = self.root / "inbox" / "inbox_D.jsonl"
        path.write_text(
            "".join(
                json.dumps(row, ensure_ascii=False) + "\n" for row in (self.DERIVED, second)
            ),
            encoding="utf-8",
        )
        loaded = store.load_store(self.root)
        body = "\n".join(ask.render(loaded, loaded.by_id["S-1"], full=False))
        self.assertIn("daraus abgeleitet: S-6, S-7", body)

    def test_a_derivation_the_record_does_not_carry_is_named_as_not_recorded(self):
        # One renderer for ask and derivation: the line derivation always
        # printed for an older record without a derivation text.
        record = dict(self.DERIVED)
        del record["derivation"]
        loaded = self.with_derived(record)
        body = "\n".join(ask.render(loaded, loaded.by_id["S-6"], full=False))
        self.assertIn("abgeleitet aus: S-4, S-1", body)
        self.assertIn("Ableitung: not recorded (older record)", body)

    def test_a_derived_statement_that_also_carries_a_beleg_shows_both(self):
        record = dict(self.DERIVED, belege=list(fixture_store.STATEMENTS[0]["belege"]))
        loaded = self.with_derived(record)
        body = "\n".join(ask.render(loaded, loaded.by_id["S-6"], full=False))
        self.assertIn("abgeleitet aus: S-4, S-1", body)
        self.assertIn("Beleg: invented_measurement_2026", body)

    # --- the command line ---------------------------------------------------

    def test_cli_prints_the_hits_and_a_summary(self):
        code, out = run_cli(["--store", str(self.root), "ask", "Sollwert"])
        self.assertEqual(code, 0)
        self.assertIn("S-1 · attested · discussable", out)
        self.assertIn("discussable set only", out)

    def test_cli_json_is_one_answer_of_statement_objects_with_their_home_file(self):
        code, out = run_cli(["--store", str(self.root), "ask", "Sollwert", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(
            list(payload),
            [
                "query", "count", "roots", "near_hits", "near_hits_total",
                "match", "word_counts", "depth", "nodes", "edges", "warnings",
            ],
        )
        self.assertEqual(payload["query"]["words"], ["Sollwert"])
        self.assertEqual(payload["count"], len(payload["roots"]))
        self.assertEqual([node["id"] for node in payload["nodes"]], payload["roots"])
        first = next(node for node in payload["nodes"] if node["id"] == "S-1")
        record = self.store.by_id["S-1"].record
        self.assertEqual(first["home"], "statements.jsonl")
        self.assertTrue(first["discussable"])
        self.assertEqual(first["text"], record["text"])
        self.assertEqual(first["status"], record["status"])
        self.assertEqual(first["kind"], record["kind"])
        self.assertEqual(first["metadata"]["status_note"], record["status_note"])
        self.assertEqual(first["metadata"]["composition"], record["composition"])

    def test_cli_says_so_when_nothing_matches(self):
        code, out = run_cli(["--store", str(self.root), "ask", "Vogelscheuche"])
        self.assertEqual(code, 0)
        self.assertIn("no statements match", out)

    def test_cli_exit_1_on_a_store_problem(self):
        fixture_store.add_duplicate_home(self.root)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()):
            stderr, sys.stderr = sys.stderr, err
            try:
                code = cli.main(["--store", str(self.root), "ask", "Sollwert"])
            finally:
                sys.stderr = stderr
        self.assertEqual(code, 1)
        self.assertIn("duplicate statement ids", err.getvalue())

    def test_cli_exit_2_on_a_usage_problem(self):
        with self.assertRaises(SystemExit) as caught:
            with redirect_stdout(io.StringIO()):
                stderr, sys.stderr = sys.stderr, io.StringIO()
                try:
                    cli.main(["--store", str(self.root), "ask"])
                finally:
                    sys.stderr = stderr
        self.assertEqual(caught.exception.code, 2)


WORDS = [
    {
        "id": "N-1",
        "text": "Die Musikalität der Gruppen wächst.",
        "kind": "causal",
        "composition": "atomic",
        "status": "proposed",
        "belege": [],
    },
    {
        "id": "N-2",
        "text": "Musikalisch klingen die Gärten.",
        "kind": "classification",
        "composition": "atomic",
        "status": "proposed",
        "belege": [],
    },
    {
        "id": "N-3",
        "text": "Die Gruppenmusikalität hat er gemacht.",
        "kind": "causal",
        "composition": "atomic",
        "status": "proposed",
        "belege": [],
    },
    {
        "id": "N-4",
        "text": "Ein explosiver Garten zeigt Explosion.",
        "kind": "classification",
        "composition": "atomic",
        "status": "proposed",
        "belege": [],
    },
]

# Enough statements carrying one common word to run into the near-hit cap.
WORDS += [
    {
        "id": f"M-{number:02d}",
        "text": f"Eine Aussage über Zahlen, Nummer {number:02d}.",
        "kind": "classification",
        "composition": "atomic",
        "status": "proposed",
        "belege": [],
    }
    for number in range(1, 13)
]


class MatchingTest(unittest.TestCase):
    """Word-start matching over light stems, the fallback, and near hits."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")
        (self.root / "inbox" / "inbox_N.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in WORDS),
            encoding="utf-8",
        )
        self.store = store.load_store(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def ids(self, *args, **kwargs) -> list[str]:
        return [s.id for s in ask.select(self.store, *args, **kwargs)]

    # --- pairs that must meet -----------------------------------------------

    def test_musikalisch_finds_musikalitaet(self):
        self.assertIn("N-1", self.ids(["musikalisch"]))

    def test_gaerten_finds_garten(self):
        self.assertEqual(sorted(self.ids(["Gärten"])), ["N-2", "N-4"])

    def test_gruppe_finds_gruppen(self):
        self.assertIn("N-1", self.ids(["Gruppe"]))

    def test_explosiv_finds_aggression(self):
        self.assertIn("N-4", self.ids(["explosiv"]))

    def test_a_hyphenated_term_is_still_found_by_one_of_its_parts(self):
        self.assertIn("S-1", self.ids(["Sollwert"]))
        self.assertIn("S-5", self.ids(["Sicherheits-Sollwert"]))

    # --- pairs that must not meet -------------------------------------------

    def test_a_short_word_no_longer_hides_inside_a_longer_one(self):
        self.assertEqual(self.ids(["ich"]), [])

    def test_macht_does_not_match_gemacht(self):
        self.assertNotIn("N-3", self.ids(["macht"]))

    def test_the_fallback_is_shut_below_six_characters(self):
        # 'macht' is a substring of 'gemacht' and stays out all the same.
        self.assertIn("gemacht", self.store.by_id["N-3"].text)
        self.assertEqual(ask.match_kinds(self.store, self.store.by_id["N-3"], ["macht"]),
                         {"macht": None})

    # --- the substring fallback ---------------------------------------------

    def test_a_closed_compound_answers_through_the_fallback(self):
        self.assertIn("N-3", self.ids(["Musikalität"]))
        self.assertEqual(
            ask.match_kinds(self.store, self.store.by_id["N-3"], ["Musikalität"]),
            {"Musikalität": "substring"},
        )

    def test_a_word_start_hit_is_recorded_as_a_stem_hit(self):
        self.assertEqual(
            ask.match_kinds(self.store, self.store.by_id["N-1"], ["Musikalität"]),
            {"Musikalität": "stem"},
        )

    # --- near hits -----------------------------------------------------------

    def test_a_single_word_question_has_no_near_hits(self):
        found = ask.search(self.store, ["Vogelscheuche"])
        self.assertEqual(found["hits"], [])
        self.assertEqual(found["near"], [])

    def test_near_hits_name_the_word_they_miss(self):
        found = ask.search(self.store, ["Musikalität", "Vogelscheuche"])
        self.assertEqual(found["hits"], [])
        self.assertEqual(
            [(statement.id, missing) for statement, missing in found["near"]],
            [("N-1", "Vogelscheuche"), ("N-2", "Vogelscheuche"), ("N-3", "Vogelscheuche")],
        )

    def test_full_hits_stand_before_near_hits(self):
        found = ask.search(self.store, ["Musikalität", "Gruppen"])
        self.assertEqual([s.id for s in found["hits"]], ["N-1", "N-3"])
        self.assertEqual([s.id for s, _ in found["near"]], ["N-2"])

    def test_limit_is_the_hits_cap_and_leaves_the_near_hits_alone(self):
        found = ask.search(self.store, ["Musikalität", "Gruppen"], limit=1)
        self.assertEqual([s.id for s in found["hits"]], ["N-1"])
        self.assertEqual([s.id for s, _ in found["near"]], ["N-2"])

    def test_near_hits_carrying_the_rarer_word_come_first(self):
        # 'Gruppen' matches N-1 and N-3, 'explosiv' only N-4 — so the near
        # hit carrying the rare word, missing the common one, stands first.
        found = ask.search(self.store, ["Gruppen", "explosiv"])
        self.assertEqual(found["hits"], [])
        self.assertEqual(
            [(s.id, missing) for s, missing in found["near"]],
            [("N-4", "Gruppen"), ("N-1", "explosiv"), ("N-3", "explosiv")],
        )

    def test_near_hits_are_capped_at_ten_by_default(self):
        found = ask.search(self.store, ["Aussage", "Vogelscheuche"])
        self.assertGreater(found["near_total"], 10)
        self.assertEqual(len(found["near"]), 10)

    def test_near_zero_shows_none_and_still_counts_them(self):
        found = ask.search(self.store, ["Musikalität", "Vogelscheuche"], near_limit=0)
        self.assertEqual(found["near"], [])
        self.assertEqual(found["near_total"], 3)
        self.assertEqual(found["match"], {})

    def test_a_wider_near_shows_them_all(self):
        found = ask.search(self.store, ["Aussage", "Vogelscheuche"], near_limit=50)
        self.assertEqual(len(found["near"]), found["near_total"])

    def test_a_near_hit_is_never_counted_as_a_hit(self):
        self.assertEqual(self.ids(["Musikalität", "Vogelscheuche"]), [])

    # --- the command line and the JSON ---------------------------------------

    def test_json_counts_the_full_hits_and_names_the_near_ones(self):
        _, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Musikalität", "Gruppen", "--json"]
        )
        payload = json.loads(out)
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["roots"], ["N-1", "N-3"])
        self.assertEqual(payload["near_hits"], [{"id": "N-2", "missing": "Gruppen"}])
        self.assertEqual(payload["near_hits_total"], 1)
        self.assertEqual(payload["match"]["N-3"], {"Musikalität": "substring", "Gruppen": "stem"})

    def test_a_near_hit_is_a_node_so_it_can_be_read(self):
        _, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Musikalität", "Gruppen", "--json"]
        )
        payload = json.loads(out)
        ids = [node["id"] for node in payload["nodes"]]
        self.assertIn("N-2", ids)
        self.assertNotIn("N-2", payload["roots"])

    def test_cli_sets_the_near_hits_apart_and_marks_the_fallback(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Musikalität", "Gruppen"]
        )
        self.assertEqual(code, 0)
        self.assertIn("Near hits — all words but one:", out)
        self.assertIn("near hit · missing 'Gruppen'", out)
        self.assertIn("inside a word: 'Musikalität'", out)
        self.assertIn("2 statements", out)
        self.assertIn("1 near hits besides", out)

    def test_cli_says_plainly_when_only_near_hits_are_left(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Musikalität", "Vogelscheuche"]
        )
        self.assertEqual(code, 0)
        self.assertIn("no statement matches every word; 3 near hits", out)
        self.assertNotIn("no statements match", out)

    def test_nothing_at_all_still_says_nothing_matches(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "Vogelscheuche", "Nashorn"]
        )
        self.assertEqual(code, 0)
        self.assertIn("no statements match", out)

    def test_cli_names_the_total_and_the_shown_count_when_it_caps(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Aussage", "Vogelscheuche"]
        )
        self.assertEqual(code, 0)
        self.assertIn("14 near hits, 10 shown (--near N for more)", out)

    def test_cli_near_zero_shows_none_and_still_says_how_many(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Aussage", "Vogelscheuche", "--near", "0"]
        )
        self.assertEqual(code, 0)
        self.assertIn("14 near hits, 0 shown (--near N for more)", out)
        self.assertNotIn("near hit · missing", out)

    def test_cli_near_fifty_shows_them_all(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Aussage", "Vogelscheuche",
             "--near", "50", "--json"]
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["near_hits_total"], 14)
        self.assertEqual(len(payload["near_hits"]), 14)
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["roots"], [])

    def test_cli_refuses_a_negative_near(self):
        with self.assertRaises(SystemExit) as caught:
            with redirect_stdout(io.StringIO()):
                stderr, sys.stderr = sys.stderr, io.StringIO()
                try:
                    cli.main(
                        ["--store", str(self.root), "ask", "Aussage", "--near", "-1"]
                    )
                finally:
                    sys.stderr = stderr
        self.assertEqual(caught.exception.code, 2)

    def test_only_the_shown_near_hits_are_nodes(self):
        _, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Aussage", "Vogelscheuche",
             "--near", "2", "--json"]
        )
        payload = json.loads(out)
        shown = [entry["id"] for entry in payload["near_hits"]]
        self.assertEqual([node["id"] for node in payload["nodes"]], shown)
        self.assertEqual(sorted(payload["match"]), sorted(shown))

    def test_a_quote_only_hit_is_still_marked_with_the_new_matcher(self):
        code, out = run_cli(["--store", str(self.root), "ask", "AAAA", "--quotes"])
        self.assertEqual(code, 0)
        self.assertIn("X-1 · proposed · discussable · matched in Beleg quote", out)


    # --- OR is the default, --and the switch ---------------------------------

    def test_any_word_is_a_hit_by_default(self):
        found = ask.search(self.store, ["Musikalität", "Vogelscheuche"], all_words=False)
        self.assertEqual([s.id for s in found["hits"]], ["N-1", "N-2", "N-3"])
        self.assertEqual(found["near"], [])

    def test_hits_carrying_more_words_come_first(self):
        found = ask.search(self.store, ["Musikalität", "Gruppen"], all_words=False)
        self.assertEqual([s.id for s in found["hits"]], ["N-1", "N-3", "N-2"])

    def test_every_word_is_counted_on_its_own(self):
        found = ask.search(self.store, ["Musikalität", "Vogelscheuche"])
        self.assertEqual(found["word_counts"], {"Musikalität": 3, "Vogelscheuche": 0})

    def test_cli_names_the_words_a_hit_carries(self):
        _, out = run_cli(["--store", str(self.root), "ask", "Musikalität", "Gruppen"])
        self.assertIn("N-2 · proposed · discussable · 1 of 2 words: 'Musikalität'", out)
        self.assertLess(out.index("N-3 ·"), out.index("N-2 ·"))
        self.assertIn("each word on its own: 'Musikalität' 3 · 'Gruppen' 2", out)

    def test_cli_and_zero_shows_each_words_own_count(self):
        _, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "--near", "0",
             "Musikalität", "Vogelscheuche"]
        )
        self.assertIn("each word on its own: 'Musikalität' 3 · 'Vogelscheuche' 0", out)

if __name__ == "__main__":
    unittest.main()
