"""Tests for the door's command line (system/door/cli.py).

cli.py knows no command.  It owns the program, --store and the exit codes;
each command module registers its own subparser.  These tests pin that the
registry finds what is there, skips what is not written yet, and hides no
error inside a module that does exist.
"""

from __future__ import annotations

import io
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import ask, cli, derivation, notes, segmentations, statement  # noqa: E402


class CommandRegistryTest(unittest.TestCase):
    def test_commands_are_named_in_the_order_of_the_loop(self):
        # instructions is the brief, read before anything else; index is the
        # read side's derived index and stands with ask;
        # create and import_files are development acts, not steps of the
        # loop, so they come after the five; backup is no act at all and
        # comes last.  The
        # tuple names modules; the command word import_files registers is
        # import-files, and belege_in_doc registers belege.
        self.assertEqual(
            cli.COMMANDS,
            (
                "instructions",
                "ask",
                "index",
                "derivation",
                "chains",
                "segmentations",
                "notes",
                "statement",
                "belege_in_doc",
                "waiting",
                "ingest",
                "origin",
                "beleg",
                "link",
                "select",
                "apply",
                "create",
                "import_files",
                "backup",
            ),
        )

    def test_a_command_module_that_exists_is_loaded(self):
        self.assertIs(cli.load_command("ask"), ask)
        self.assertIs(cli.load_command("derivation"), derivation)
        self.assertIs(cli.load_command("segmentations"), segmentations)
        self.assertIs(cli.load_command("notes"), notes)
        self.assertIs(cli.load_command("statement"), statement)

    def test_a_module_not_written_yet_comes_back_as_none(self):
        self.assertIsNone(cli.load_command("nicht_geschrieben"))

    def test_every_registered_command_module_exposes_register(self):
        for name in cli.COMMANDS:
            module = cli.load_command(name)
            if module is None:
                continue
            self.assertTrue(
                callable(getattr(module, "register", None)),
                f"door/{name}.py must expose register(subparsers)",
            )

    def test_the_parser_offers_the_commands_that_exist(self):
        out = io.StringIO()
        with redirect_stdout(out):
            with self.assertRaises(SystemExit):
                cli.main(["--help"])
        text = out.getvalue()
        self.assertIn("ask", text)
        self.assertIn("derivation", text)
        self.assertIn("notes", text)
        # Nothing is said about a command that is not written yet.
        for name in ("ingest", "select", "apply"):
            if cli.load_command(name) is None:
                self.assertNotIn(f"    {name} ", text)

    def test_a_missing_module_costs_no_output(self):
        out, err = io.StringIO(), io.StringIO()
        stderr, sys.stderr = sys.stderr, err
        try:
            with redirect_stdout(out):
                cli.build_parser()
        finally:
            sys.stderr = stderr
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_the_store_option_survives_the_move(self):
        parser = cli.build_parser()
        args = parser.parse_args(["--store", "/anderer/pfad", "ask", "wort"])
        self.assertEqual(args.store, Path("/anderer/pfad"))
        self.assertIs(args.handler, ask.run)

    def test_the_default_store_is_left_to_main(self):
        # main() resolves it from the profile (test_door_profile.py).
        args = cli.build_parser().parse_args(["ask", "wort"])
        self.assertIsNone(args.store)


class BrokenModuleTest(unittest.TestCase):
    """A module that exists but does not import must not be swallowed.

    Built in a temporary package rather than in system/door/, so a failing
    test cannot leave a broken module behind for anyone else.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.package = "door_test_package"
        root = Path(self.tmp.name) / self.package
        root.mkdir()
        (root / "__init__.py").write_text("", encoding="utf-8")
        (root / "kaputt.py").write_text(
            textwrap.dedent(
                """
                raise RuntimeError("dieser Modulfehler darf nicht verschluckt werden")
                """
            ),
            encoding="utf-8",
        )
        (root / "heil.py").write_text("def register(sub):\n    pass\n", encoding="utf-8")
        sys.path.insert(0, self.tmp.name)

    def tearDown(self) -> None:
        sys.path.remove(self.tmp.name)
        for name in list(sys.modules):
            if name == self.package or name.startswith(self.package + "."):
                del sys.modules[name]
        self.tmp.cleanup()

    def test_an_error_inside_an_existing_module_is_raised(self):
        with self.assertRaises(RuntimeError) as caught:
            cli.load_command("kaputt", self.package)
        self.assertIn("verschluckt", str(caught.exception))

    def test_a_healthy_module_in_the_same_package_loads(self):
        module = cli.load_command("heil", self.package)
        self.assertTrue(callable(module.register))

    def test_a_missing_module_in_the_same_package_is_none(self):
        self.assertIsNone(cli.load_command("gibtesnicht", self.package))


class ExitCodeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_0_when_the_question_is_answered(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--store", str(self.root), "ask", "Sollwert"]), 0)

    def test_1_on_a_store_problem(self):
        err = io.StringIO()
        stderr, sys.stderr = sys.stderr, err
        try:
            with redirect_stdout(io.StringIO()):
                code = cli.main(["--store", str(self.root), "ask", "x", "--status", "erfunden"])
        finally:
            sys.stderr = stderr
        self.assertEqual(code, 1)
        self.assertIn("unknown status", err.getvalue())

    def test_2_on_an_unknown_command(self):
        stderr, sys.stderr = sys.stderr, io.StringIO()
        try:
            with self.assertRaises(SystemExit) as caught:
                cli.main(["--store", str(self.root), "gibtesnicht"])
        finally:
            sys.stderr = stderr
        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
