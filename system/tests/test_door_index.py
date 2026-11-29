"""Tests for the derived read-side index (system/door/index.py) and ask --mode."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import ask, cli, index, stem, store  # noqa: E402

SYNONYMS = {"kollektiv": "gruppe", "autonomie": "autonomieanspruch", "abhangig": "abhangigkeit"}


def fake_embedder(texts: list[str]) -> tuple[list[list[float]], int]:
    """A deterministic stand-in: a bag of stems hashed into 1024 dimensions.

    Two texts sharing words are near; a synonym in SYNONYMS is folded onto
    its partner so that «Kollektiv» finds «Gruppe» by "meaning".
    """
    vectors = []
    tokens = 0
    for text in texts:
        vector = [0.0] * index.DIMS
        for word in stem.tokens(text):
            word = SYNONYMS.get(word, word)
            word = stem.stem(word)
            slot = int(hashlib.sha256(word.encode()).hexdigest(), 16) % index.DIMS
            vector[slot] += 1.0
            tokens += 1
        vectors.append(vector)
    return vectors, tokens


def run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(argv)
    return code, out.getvalue()


class IndexTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")
        self.store = store.load_store(self.root)
        self.calls: list[list[str]] = []

        def counting(texts):
            self.calls.append(list(texts))
            return fake_embedder(texts)

        self.embedder = counting
        self._real = index.openai_embedder
        index.openai_embedder = counting

    def tearDown(self) -> None:
        index.openai_embedder = self._real
        self.tmp.cleanup()

    # --- building -------------------------------------------------------------

    def test_status_before_any_build(self):
        report = index.status(self.root, self.store)
        self.assertFalse(report["exists"])
        self.assertEqual(report["to_embed"], len(self.store.statements))

    def test_refresh_builds_once_and_is_idempotent(self):
        first = index.refresh(self.root, self.store, embedder=self.embedder)
        self.assertTrue(first.rebuilt)
        self.assertEqual(first.embedded, len(self.store.statements))
        self.assertTrue(index.index_path(self.root).is_file())
        second = index.refresh(self.root, self.store, embedder=self.embedder)
        self.assertFalse(second.rebuilt)
        self.assertEqual(second.embedded, 0)
        self.assertEqual(len(self.calls), 1)
        report = index.status(self.root, self.store)
        self.assertTrue(report["fresh"])
        self.assertEqual(report["to_embed"], 0)
        self.assertEqual(report["vectors"], len(self.store.statements))

    def test_no_embed_leaves_vectors_for_later(self):
        done = index.refresh(self.root, self.store, embed=False)
        self.assertTrue(done.rebuilt)
        self.assertEqual(done.embedded, 0)
        self.assertEqual(done.missing, len(self.store.statements))
        self.assertEqual(self.calls, [])
        later = index.refresh(self.root, self.store, embedder=self.embedder)
        self.assertFalse(later.rebuilt)
        self.assertEqual(later.embedded, len(self.store.statements))

    def test_a_changed_store_rebuilds_but_reuses_vectors(self):
        index.refresh(self.root, self.store, embedder=self.embedder)
        changed = store.load_store(self.root)
        changed.statements[0].record["text"] = "Ein ganz neuer Wortlaut."
        done = index.refresh(self.root, changed, embedder=self.embedder)
        self.assertTrue(done.rebuilt)
        self.assertEqual(done.embedded, 1)
        self.assertEqual(done.reused, len(self.store.statements) - 1)
        self.assertEqual(self.calls[-1], [index.haystack(changed, changed.statements[0])])

    def test_the_store_itself_is_untouched(self):
        before = sorted(p.name for p in self.root.iterdir())
        index.refresh(self.root, self.store, embedder=self.embedder)
        after = sorted(p.name for p in self.root.iterdir())
        self.assertEqual(sorted(set(after) - set(before)), [index.INDEX_FILE])

    # --- lexical ----------------------------------------------------------------

    def hits(self, words, mode, **kwargs):
        index.refresh(self.root, self.store, embedder=self.embedder)
        allowed = ask.candidates(self.store, kwargs.pop("show_all", False))
        answer = index.search(
            self.root,
            self.store,
            words,
            mode,
            allowed,
            kwargs.pop("limit", None),
            embedder=self.embedder,
            fallback=lambda s: ask.match_kinds(self.store, s, words, kwargs.get("quotes", False)),
            **kwargs,
        )
        return answer

    def test_lexical_finds_the_same_statements_as_the_plain_ask(self):
        for words in (["Sicherheit"], ["Sollwert"], ["Sicherheit", "Sollwert"], ["Autonomie"]):
            plain = {s.id for s in ask.select(self.store, words)}
            ranked = {hit.id for hit in self.hits(words, "lexical").hits}
            self.assertEqual(ranked, plain, words)

    def test_lexical_or_finds_the_same_statements_as_the_plain_or_ask(self):
        for words in (["Sicherheit", "Sollwert"], ["Sicherheit", "Autonomie"], ["anspruch", "Sollwert"]):
            plain = {
                s.id for s in ask.search(self.store, words, all_words=False)["hits"]
            }
            ranked = {hit.id for hit in self.hits(words, "lexical", all_words=False).hits}
            self.assertEqual(ranked, plain, words)

    def test_ask_mode_lexical_reports_each_words_own_count(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "--and", "Sicherheit", "Gibtesnicht",
             "--mode", "lexical"]
        )
        self.assertEqual(code, 0)
        self.assertIn("'Gibtesnicht' 0", out)
        self.assertIn("each word on its own: 'Sicherheit' ", out)

    def test_lexical_is_ranked_and_stays_out_of_quotes_by_default(self):
        answer = self.hits(["Sicherheit"], "lexical")
        ranks = [hit.lexical_rank for hit in answer.hits]
        self.assertEqual(ranks, list(range(1, len(ranks) + 1)))
        self.assertTrue(all(hit.semantic_rank is None for hit in answer.hits))
        plain_quote = {s.id for s in ask.select(self.store, ["Sicherheit"], quotes=True)}
        with_quotes = {hit.id for hit in self.hits(["Sicherheit"], "lexical", quotes=True).hits}
        self.assertEqual(with_quotes, plain_quote)

    def test_lexical_keeps_the_compound_fallback_marked(self):
        # «Autonomie» stands at a word start; «anspruch» ends «Autonomieanspruch».
        answer = self.hits(["anspruch"], "lexical")
        self.assertEqual([hit.id for hit in answer.hits], ["X-1"])
        self.assertEqual(answer.hits[0].fallback, ["anspruch"])
        self.assertEqual(answer.hits[0].lexical_rank, 1)

    def test_lexical_respects_the_discussable_set(self):
        default = {hit.id for hit in self.hits(["Sicherheit"], "lexical").hits}
        everything = {hit.id for hit in self.hits(["Sicherheit"], "lexical", show_all=True).hits}
        self.assertNotIn("S-2", default)
        self.assertIn("S-2", everything)

    # --- semantic and hybrid -------------------------------------------------------

    def test_semantic_ranks_every_statement_and_finds_by_meaning(self):
        answer = self.hits(["Kollektiv"], "semantic", limit=None)
        self.assertEqual(len(answer.hits), len(ask.candidates(self.store)))
        self.assertTrue(all(hit.lexical_rank is None for hit in answer.hits))
        self.assertEqual(answer.hits[0].semantic_rank, 1)
        self.assertGreater(answer.query_tokens, 0)
        self.assertEqual(self.calls[-1], ["Kollektiv"])
        # No word in common, still first by the fake's synonym.
        self.assertEqual({s.id for s in ask.select(self.store, ["Kollektiv"])}, set())
        top = self.hits(["Abhängig"], "semantic", limit=1).hits
        self.assertEqual(top[0].id, "X-1")

    def test_another_phrasing_brings_its_own_top_up(self):
        # «Sollwert» alone leaves the Autonomie statement far down; with a
        # second phrasing naming «Abhängig» the top of each phrasing stands in
        # the first two, because a statement stands by its best rank — not by
        # best cosine, which would hand the answer to one phrasing's scale.
        alone = self.hits(["Sollwert"], "semantic", limit=None).hits
        self.assertNotIn("X-1", [hit.id for hit in alone[:2]])
        both = self.hits(["Sollwert"], "semantic", limit=None, also=["Abhängig"]).hits
        self.assertEqual({hit.id for hit in both[:2]}, {alone[0].id, "X-1"})
        self.assertEqual(self.calls[-1], ["Sollwert", "Abhängig"])
        hybrid = self.hits(["Sollwert"], "hybrid", limit=None, also=["Abhängig"]).hits
        by_id = {hit.id: hit for hit in hybrid}
        self.assertIsNone(by_id["X-1"].lexical_rank)
        self.assertLessEqual(by_id["X-1"].semantic_rank, 2)

    def test_hybrid_fuses_both_lists(self):
        answer = self.hits(["Sicherheit", "Sollwert"], "hybrid", limit=3)
        self.assertEqual(len(answer.hits), 3)
        first = answer.hits[0]
        self.assertEqual(first.id, "S-1")
        self.assertIsNotNone(first.lexical_rank)
        self.assertIsNotNone(first.semantic_rank)
        expected = 1 / (index.RRF_K + first.lexical_rank) + 1 / (index.RRF_K + first.semantic_rank)
        self.assertAlmostEqual(first.score, expected)
        scores = [hit.score for hit in answer.hits]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_search_without_index_says_so(self):
        with self.assertRaises(store.StoreError):
            index.search(self.root, self.store, ["x"], "lexical", self.store.statements, None)

    def test_unknown_mode_is_refused(self):
        index.refresh(self.root, self.store, embed=False)
        with self.assertRaises(store.StoreError):
            index.search(self.root, self.store, ["x"], "fuzzy", self.store.statements, None)

    # --- the command line ----------------------------------------------------------

    def test_index_command_builds_and_reports(self):
        code, out = run_cli(["--store", str(self.root), "index", "--status"])
        self.assertEqual(code, 0)
        self.assertIn("no index", out)
        code, out = run_cli(["--store", str(self.root), "index"])
        self.assertEqual(code, 0)
        self.assertIn("rebuilt", out)
        self.assertIn(f"{len(self.store.statements)} embedded", out)
        code, out = run_cli(["--store", str(self.root), "index", "--status", "--json"])
        report = json.loads(out)
        self.assertTrue(report["fresh"])
        self.assertEqual(report["to_embed"], 0)
        code, out = run_cli(["--store", str(self.root), "index"])
        self.assertIn("level with the store", out)

    def test_ask_mode_lexical_refreshes_without_embedding(self):
        code, out = run_cli(["--store", str(self.root), "ask", "Sicherheit", "--mode", "lexical"])
        self.assertEqual(code, 0)
        self.assertIn("index refreshed", out)
        self.assertIn("ranked by lexical", out)
        self.assertIn("words 1", out)
        self.assertEqual(self.calls, [])

    def test_ask_mode_hybrid_json(self):
        code, out = run_cli(
            ["--store", str(self.root), "ask", "Sicherheit", "--mode", "hybrid", "--json", "--limit", "2"]
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["query"]["mode"], "hybrid")
        self.assertEqual(payload["count"], 2)
        self.assertEqual(len(payload["ranking"]), 2)
        self.assertEqual(payload["roots"], [row["id"] for row in payload["ranking"]])
        self.assertEqual(payload["index"]["model"], index.MODEL)
        self.assertGreater(payload["index"]["query_tokens"], 0)
        self.assertEqual({node["id"] for node in payload["nodes"]} >= set(payload["roots"]), True)

    def test_ask_also_is_refused_outside_the_meaning_side(self):
        for argv in (["ask", "Sollwert", "--also", "x"], ["ask", "Sollwert", "--mode", "lexical", "--also", "x"]):
            err = io.StringIO()
            stderr, sys.stderr = sys.stderr, err
            try:
                code, _ = run_cli(["--store", str(self.root), *argv])
            finally:
                sys.stderr = stderr
            self.assertEqual(code, 1)
            self.assertIn("--also", err.getvalue())
        code, out = run_cli(["--store", str(self.root), "ask", "Sollwert", "--mode", "semantic", "--also", "Abhängig", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["query"]["also"], ["Abhängig"])

    def test_ask_default_mode_is_untouched(self):
        code, out = run_cli(["--store", str(self.root), "ask", "Sicherheit", "--json"])
        payload = json.loads(out)
        self.assertNotIn("ranking", payload)
        self.assertNotIn("mode", payload["query"])
        self.assertFalse(index.index_path(self.root).exists())


class MatchExpressionTest(unittest.TestCase):
    def test_words_become_prefix_atoms_over_stems(self):
        self.assertEqual(index.match_expression(["Musikalität"], False), '(stems : "musikal"*)')
        self.assertEqual(
            index.match_expression(["Sicherheits-Sollwert"], False),
            '(stems : "sicher"* AND stems : "sollwert"*)',
        )
        self.assertEqual(index.match_expression(["Gruppe"], True), '({stems quotes} : "grupp"*)')
        self.assertIsNone(index.match_expression(["…"], False))

    def test_fts_syntax_in_a_word_is_inert(self):
        self.assertEqual(index.match_expression(['a"b OR c'], False), '(stems : "a"* AND stems : "b"* AND stems : "or"* AND stems : "c"*)')

    def test_words_are_or_ed_unless_all_are_asked_for(self):
        self.assertEqual(
            index.match_expression(["Gruppe", "Sicherheits-Sollwert"], False, all_words=False),
            '(stems : "grupp"*) OR (stems : "sicher"* AND stems : "sollwert"*)',
        )
        self.assertEqual(
            index.match_expression(["Gruppe", "Sollwert"], False),
            '(stems : "grupp"*) AND (stems : "sollwert"*)',
        )


if __name__ == "__main__":
    unittest.main()
