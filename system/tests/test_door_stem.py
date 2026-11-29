"""Tests for the door's light stemmer (system/door/stem.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import stem  # noqa: E402


class StemTest(unittest.TestCase):
    def test_umlauts_and_sharp_s_fold_to_their_base_letters(self):
        self.assertEqual(stem.fold("Väter"), "vater")
        self.assertEqual(stem.fold("Größe"), "grosse")
        self.assertEqual(stem.fold("MAß"), "mass")

    def test_musikalitaet_and_musikalisch_meet(self):
        self.assertEqual(stem.stem("Musikalität"), stem.stem("musikalisch"))

    def test_vaeter_and_vater_meet(self):
        self.assertEqual(stem.stem("Väter"), stem.stem("Vater"))

    def test_gruppe_and_gruppen_meet(self):
        self.assertEqual(stem.stem("Gruppe"), stem.stem("Gruppen"))

    def test_explosiv_and_explosion_meet(self):
        self.assertEqual(stem.stem("explosiv"), stem.stem("Explosion"))

    def test_dominanz_dominant_and_dominance_meet(self):
        self.assertEqual(stem.stem("Dominanz"), stem.stem("dominant"))
        self.assertEqual(stem.stem("Dominanz"), stem.stem("dominance"))

    def test_an_ism_finds_its_adjective(self):
        self.assertTrue(
            stem.starts_a_word("authoritarianism", stem.forms("an authoritarian attitude"))
        )
        self.assertTrue(
            stem.starts_a_word("Autoritarismus", stem.forms("eine autoritäre Haltung"))
        )

    def test_the_head_of_a_closed_compound_is_found(self):
        self.assertTrue(stem.ends_a_word("Bank", stem.forms("Die Gartenbänke stehen.")))
        self.assertTrue(stem.ends_a_word("Gruppe", stem.forms("gegenüber Wandergruppen")))

    def test_a_participle_is_not_a_compound(self):
        self.assertFalse(stem.ends_a_word("macht", stem.forms("gemacht")))
        self.assertFalse(stem.ends_a_word("ich", stem.forms("mich sich Bereich")))

    def test_a_short_word_is_left_whole(self):
        self.assertEqual(stem.stem("ich"), "ich")
        self.assertEqual(stem.stem("Maß"), "mass")

    def test_english_suffixes_are_stripped_too(self):
        self.assertEqual(stem.stem("bindings"), stem.stem("binding"))
        self.assertEqual(stem.stem("securities"), stem.stem("security"))

    def test_a_hyphenated_compound_yields_its_parts_too(self):
        found = stem.tokens("Sicherheits-Sollwert")
        self.assertIn("sicherheits-sollwert", found)
        self.assertIn("sicherheits", found)
        self.assertIn("sollwert", found)

    def test_a_query_names_the_parts_and_not_the_compound(self):
        self.assertEqual(
            stem.leaf_tokens("Sicherheits-Sollwert"), ["sicherheits", "sollwert"]
        )

    def test_forms_carry_both_the_folded_word_and_its_stem(self):
        found = stem.forms("Gruppen")
        self.assertIn("gruppen", found)
        self.assertIn("grupp", found)

    def test_a_word_start_is_not_a_word_middle(self):
        self.assertFalse(stem.starts_a_word("ich", stem.forms("Sicherheit")))
        self.assertFalse(stem.starts_a_word("macht", stem.forms("gemacht")))
        self.assertTrue(stem.starts_a_word("sicher", stem.forms("Sicherheit")))


if __name__ == "__main__":
    unittest.main()
