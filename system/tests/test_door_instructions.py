"""Tests for the door's brief (system/door/instructions.py)."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import invented_profile  # noqa: E402,F401  (no test reads its runner's profile)

from door import cli, instructions  # noqa: E402


def run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(argv)
    return code, out.getvalue()


class InstructionsTest(unittest.TestCase):
    def test_the_whole_brief_prints_as_the_file(self):
        code, out = run_cli(["instructions"])
        self.assertEqual(code, 0)
        self.assertEqual(out, instructions.BRIEF_PATH.read_text(encoding="utf-8"))
        self.assertTrue(out.startswith("brief version"))

    def test_the_brief_says_how_to_ask_in_both_languages(self):
        code, out = run_cli(["instructions", "--section", "asking"])
        self.assertEqual(code, 0)
        for phrase in ("--also", "--mode semantic", "German and English", "best rank"):
            self.assertIn(phrase, out)
        self.assertNotIn("## honesty", out)

    def test_the_brief_says_links_read_from_both_sides_and_the_chain_is_read_whole(self):
        code, out = run_cli(["instructions", "--section", "reading"])
        self.assertEqual(code, 0)
        for phrase in (
            "both sides",
            "gestützt durch",
            "widersprochen durch",
            "whole chain",
            "never from the direct neighbours alone",
            "statement show ID...",
            "`chain`",
        ):
            self.assertIn(phrase, out)

    def test_every_section_is_reachable_and_an_unknown_one_is_refused(self):
        parts = instructions.sections()
        self.assertEqual(
            list(parts), ["version", "first", "asking", "reading", "honesty", "writing", "calling"]
        )
        for name in parts:
            code, out = run_cli(["instructions", "--section", name])
            self.assertEqual(code, 0, name)
            self.assertTrue(out.strip(), name)
        err = io.StringIO()
        stderr, sys.stderr = sys.stderr, err
        try:
            code, _ = run_cli(["instructions", "--section", "erfunden"])
        finally:
            sys.stderr = stderr
        self.assertEqual(code, 1)
        self.assertIn("asking", err.getvalue())

    def test_instructions_stands_first_among_the_commands(self):
        self.assertEqual(cli.COMMANDS[0], "instructions")


if __name__ == "__main__":
    unittest.main()
