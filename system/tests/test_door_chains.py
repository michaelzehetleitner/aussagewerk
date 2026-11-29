"""Tests for the provisional `chains` read verb (system/door/chains.py)."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
import test_door_presenter as presenter_tests  # noqa: E402
from door import chains, cli  # noqa: E402


def run_cli(root: Path, *words: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--store", str(root), *words])
    return code, out.getvalue() + err.getvalue()


def json_of(root: Path, *words: str) -> dict:
    code, out = run_cli(root, *words, "--json")
    assert code == 0, out
    return json.loads(out)


class ChainsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")
        path = self.root / "inbox" / "inbox_links.jsonl"
        records = (presenter_tests.DERIVED, presenter_tests.SECOND, presenter_tests.OLD)
        path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
        )

    def test_the_net_around_one_seed_is_its_whole_chain_with_every_link(self):
        net = json_of(self.root, "chains", "S-6")
        self.assertEqual(
            list(net),
            ["groups", "nodes", "edges", "shared_words", "components", "components_with_words",
             "verdict", "counts", "warnings"],
        )
        self.assertEqual(net["groups"], [
            {"name": "Saat", "kind": "ids", "words": [], "seeds": ["S-6"], "linked": 1}
        ])
        self.assertEqual(
            [n["id"] for n in net["nodes"]], ["S-1", "S-4", "S-5", "S-6", "S-7", "S-404", "X-2", "X-3"]
        )
        seed = next(n for n in net["nodes"] if n["id"] == "S-6")
        self.assertTrue(seed["seed"] and seed["linked"])
        self.assertEqual((seed["groups"], seed["chain_others"], seed["chain_reach"]), (["Saat"], 7, 3))
        self.assertEqual([l["phrase"] for l in seed["links"]], ["abgeleitet aus", "abgeleitet aus", "daraus abgeleitet"])
        dangling = next(n for n in net["nodes"] if n["id"] == "S-404")
        self.assertFalse(dangling["available"])
        self.assertEqual(
            sorted((e["from"], e["to"], e["link_type"]) for e in net["edges"]),
            sorted([
                ("S-6", "S-4", "derived_from"), ("S-6", "S-1", "derived_from"),
                ("S-7", "S-1", "derived_from"), ("S-7", "S-6", "derived_from"),
                ("S-7", "X-2", "contradicts"),
                ("X-3", "S-5", "merge_candidate"), ("X-3", "S-1", "components"), ("X-3", "S-404", "components"),
            ]),
        )
        contradiction = next(e for e in net["edges"] if e["link_type"] == "contradicts")
        self.assertEqual((contradiction["phrase"], contradiction["phrase_back"], contradiction["rests_on"]),
                         ("widerspricht", "widersprochen durch", False))
        self.assertEqual(len(net["components"]), 1)
        self.assertEqual((net["components"][0]["size"], net["components"][0]["groups"]), (8, {"Saat": 1}))
        self.assertEqual(net["counts"], {
            "seeds": 1, "nodes": 8, "linked": 8, "unlinked_seeds": 0, "chain_only": 7, "edges": 8, "islands": 1,
            "shared_words": 7, "unlinked_seeds_with_a_shared_word": 0, "islands_with_words": 1,
            "bordering_another_group_by_word": 0,
        })
        self.assertTrue(all(n["reached_from"] == ["Saat"] for n in net["nodes"]))
        self.assertTrue(all(n["word_linked_to"] == [] for n in net["nodes"]))
        self.assertEqual(
            net["verdict"],
            {"groups": 1, "components_with_every_group": 1, "connected": True, "seed_islands": 1,
             "components_with_every_group_with_words": 1, "connected_with_words": True,
             "seed_islands_with_words": 1},
        )
        # Two seeds of one group in two islands: apart; in one island: together.
        apart = json_of(self.root, "chains", "S-6", "X-2", "S-2")
        self.assertEqual((apart["verdict"]["connected"], apart["verdict"]["seed_islands"]), (True, 1))
        code, text = run_cli(self.root, "chains", "S-6", "S-2")
        self.assertIn("Die Saat-Aussagen hängen zusammen", text)

    def test_a_question_is_a_group_and_two_groups_get_a_verdict(self):
        net = json_of(self.root, "chains", "X-3", "--ask", "Normverletzung")
        self.assertEqual([g["name"] for g in net["groups"]], ["Saat", "Normverletzung"])
        self.assertEqual(net["groups"][1]["seeds"], ["S-6"])
        self.assertTrue(all("question_word" in item for item in net["shared_words"]))
        asked = json_of(self.root, "chains", "--ask", "Sollwert")
        sollwert = next(item for item in asked["shared_words"] if item["word"] == "Sollwert")
        self.assertTrue(sollwert["question_word"])
        self.assertFalse(next(item for item in asked["shared_words"] if item["word"] == "Satz")["question_word"])
        self.assertTrue(net["verdict"]["connected"])
        self.assertEqual(net["components"][0]["groups"], {"Saat": 1, "Normverletzung": 1})
        # Every member of the shared island is reached from both groups.
        self.assertTrue(all(n["reached_from"] == ["Saat", "Normverletzung"] for n in net["nodes"]))
        # A seed of one group that shares a word with the other's island
        # borders on it: S-2 says "Aussage", so does S-5 of Sollwert's island.
        bordered = json_of(self.root, "chains", "S-2", "--ask", "Sollwert")
        s2 = next(n for n in bordered["nodes"] if n["id"] == "S-2")
        s5 = next(n for n in bordered["nodes"] if n["id"] == "S-5")
        self.assertEqual((s2["reached_from"], s2["word_linked_to"]), (["Saat"], ["Sollwert"]))
        self.assertEqual((s5["reached_from"], s5["word_linked_to"]), (["Sollwert"], ["Saat"]))
        # S-2 borders Sollwert's island by "Aussage" and "Sicherheit"; on the
        # other side S-5 and X-2 (Aussage), S-1 and X-3 (Sicherheit) border Saat.
        self.assertEqual(
            sorted(n["id"] for n in bordered["nodes"] if n["word_linked_to"]),
            ["S-1", "S-2", "S-5", "X-2", "X-3"],
        )
        self.assertEqual(bordered["counts"]["bordering_another_group_by_word"], 5)
        bridges = [item for item in bordered["shared_words"] if item["bridge"]]
        # "Sicherheit" folds with the term label's "Sicherheits"; the term's
        # whole label "benötigte Sicherheit" (T-2 on S-1) is a word of its own.
        self.assertEqual(
            [(item["word"], item["groups"]) for item in bridges],
            [
                ("Sicherheits", {"Saat": 1, "Sollwert": 3}),
                ("Aussage", {"Saat": 1, "Sollwert": 2}),
                ("benötigte Sicherheit", {"Saat": 1, "Sollwert": 1}),
            ],
        )
        code, text = run_cli(self.root, "chains", "S-2", "--ask", "Sollwert")
        self.assertIn("Brücken, Wörter in Aussagen verschiedener Gruppen: 3", text)
        self.assertIn("    Aussage · Saat 1 · Sollwert 2", text)
        # Two questions that never meet.
        apart = json_of(self.root, "chains", "--ask", "Normverletzung", "--ask", "geparkte", "--all")
        self.assertEqual(apart["groups"][1]["seeds"], ["S-2"])
        self.assertFalse(apart["verdict"]["connected"])
        self.assertEqual(apart["counts"]["unlinked_seeds"], 1)
        code, text = run_cli(self.root, "chains", "--ask", "Normverletzung", "--ask", "geparkte", "--all")
        self.assertEqual(code, 0)
        self.assertIn("Normverletzung und geparkte sind getrennt", text)
        self.assertIn("Insel 1 · 8 Aussagen · Normverletzung 1", text)

    def test_shared_words_name_what_two_statements_speak_of_without_a_link(self):
        net = json_of(self.root, "chains", "S-6")
        words = {item["key"]: item for item in net["shared_words"]}
        # Sicherheits-Sollwert on S-1, the term label on S-5 and X-3, "den
        # Sollwert" on S-7: one word, folded by the light stem, ids in store
        # order.  The term's labels count whatever their case (security, point).
        sollwert = next(item for item in net["shared_words"] if item["word"] == "Sollwert")
        self.assertEqual(sollwert["ids"], ["S-1", "S-5", "S-7", "X-3"])
        self.assertEqual((sollwert["seeds"], sollwert["unlinked_seeds"]), (0, 0))
        self.assertEqual(
            [(item["word"], item["ids"]) for item in net["shared_words"]],
            [
                ("Sollwert", ["S-1", "S-5", "S-7", "X-3"]),
                ("security set point", ["S-1", "S-5", "X-3"]),
                ("Sicherheits", ["S-1", "S-5", "X-3"]),
                ("Sicherheits-Sollwert", ["S-1", "S-5", "X-3"]),
                ("Aussage", ["S-5", "X-2"]),
                ("Beleg", ["S-4", "X-2"]),
                ("Satz", ["S-7", "X-3"]),
            ],
        )
        # "Eine", "Diese", "Je", "Der" open sentences and are no words; "Owner" is
        # an abbreviation but stands on one statement only.
        self.assertNotIn("eine", words)
        self.assertNotIn("je", words)
        # Two seeds without any stored link, joined by a word alone.
        net = json_of(self.root, "chains", "S-2", "S-3")
        self.assertEqual(net["edges"], [])
        self.assertEqual([item["word"] for item in net["shared_words"]], ["Aussage"])
        self.assertEqual(net["shared_words"][0]["unlinked_seeds"], 2)
        self.assertEqual(
            (net["verdict"]["connected"], net["verdict"]["connected_with_words"],
             net["counts"]["islands"], net["counts"]["islands_with_words"],
             net["counts"]["unlinked_seeds_with_a_shared_word"]),
            (False, True, 0, 1, 2),
        )
        self.assertEqual(net["components_with_words"][0]["ids"], ["S-2", "S-3"])
        code, text = run_cli(self.root, "chains", "S-2", "S-3")
        self.assertIn("Keine Saat-Aussage hat eine Verbindung.", text)
        self.assertIn("Wortgleichheit: 1 Wörter tragen je zwei oder mehr Aussagen", text)
        self.assertIn("  Aussage · 2 Aussagen · 2 davon sonst unverbunden", text)
        self.assertIn("Mit Wortgleichheit: die Saat-Aussagen hängen zusammen", text)

    def test_a_seed_without_links_is_in_the_answer_but_in_no_island(self):
        net = json_of(self.root, "chains", "S-2")
        self.assertEqual([(n["id"], n["linked"]) for n in net["nodes"]], [("S-2", False)])
        self.assertEqual((net["components"], net["counts"]["islands"], net["counts"]["unlinked_seeds"]), ([], 0, 1))

    def test_an_unknown_seed_is_a_warning_not_a_refusal_and_no_seed_is_refused(self):
        net = json_of(self.root, "chains", "S-999", "S-6")
        self.assertEqual(net["warnings"], ["S-999: no statement with this id in this store"])
        self.assertFalse(next(n for n in net["nodes"] if n["id"] == "S-999")["available"])
        code, text = run_cli(self.root, "chains")
        self.assertEqual(code, 1)
        self.assertIn("give seed ids, or a question with --ask", text)

    def test_html_writes_one_page_into_out_and_prints_its_path(self):
        out = Path(self.tmp.name) / "pages"
        code, text = run_cli(self.root, "chains", "S-6", "--ask", "Sollwert", "--html", "--out", str(out))
        self.assertEqual(code, 0)
        path = Path(text.strip().splitlines()[-1])
        self.assertEqual(path.parent, out)
        self.assertTrue(path.name.startswith("chains-saat-sollwert-") and path.suffix == ".html")
        page = path.read_text(encoding="utf-8")
        self.assertIn("d3.min.js", page)
        self.assertIn('"id": "S-6"', page)
        self.assertIn("Sollwert", page)
        self.assertNotIn("</script></script>", page)
        # The store is untouched: the page is the only file written.
        self.assertEqual([p.name for p in out.iterdir()], [path.name])
        # With --json the net comes back as data and names the page it wrote.
        net = json_of(self.root, "chains", "S-6", "--html", "--out", str(out))
        self.assertEqual(Path(net["page"]).parent, out)
        self.assertTrue(Path(net["page"]).exists())
        self.assertEqual(net["counts"]["nodes"], 8)

    def test_chains_stands_among_the_read_verbs(self):
        self.assertIn("chains", cli.COMMANDS)
        self.assertLess(cli.COMMANDS.index("derivation"), cli.COMMANDS.index("chains"))
        self.assertLess(cli.COMMANDS.index("chains"), cli.COMMANDS.index("ingest"))
        self.assertIn("provisional", chains.HELP)


if __name__ == "__main__":
    unittest.main()
