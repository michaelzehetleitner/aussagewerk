"""The persons of a store and who acts at its door (door/persons.py, --as).

A store without persons.json behaves exactly as before; a store made by
`create --co-author` lets its co-author enter straight in, signed with his
name.  Every person, address and store here is invented.
"""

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

import fixture_sets  # noqa: E402
import invented_profile  # noqa: E402
from door import cli, import_files, lists, persons, presenter, waiting_wordings  # noqa: E402
from door import ingest as ingest_module  # noqa: E402
from door import store as store_module  # noqa: E402
from werkbank import pages  # noqa: E402

DOLT_THERE = shutil.which(store_module.DOLT) is not None

LEGAL = """\
[person]
name = "Erika Probe"
email = "erika@example.invalid"
owner_token = "owner"

[features]
embeddings = "off"

[domain]
variant = "legal"
"""
ZED = "zed:Zed Mitautor:zed@example.invalid"


def run_cli(argv: list[str]) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue() + err.getvalue()


def ingest(root: Path, by: str, record: dict) -> tuple[int, str]:
    source = root.parent / f"probe-{by}.jsonl"
    source.write_text(store_module.dump_jsonl([record]), encoding="utf-8")
    args = argparse.Namespace(store=root, file=source, by=by, label="probe", write=True, json=False)
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        code = ingest_module.run(args, door=fixture_sets.FakeDoor())
    return code, out.getvalue()


def passage(text: str) -> dict:
    return {"text": text, "belege": [fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "Akte")]}


class PersonsTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(invented_profile.restore)
        self.addCleanup(persons.reset)
        self.where = Path(tempfile.mkdtemp(prefix="aussagewerk-persons-"))
        self.addCleanup(shutil.rmtree, self.where, True)


class ListTest(PersonsTest):
    def test_a_co_author_is_parsed_and_a_bad_list_is_named(self):
        invented_profile.use_profile(LEGAL)
        made = persons.for_new_store([ZED, "x:Name: mit Doppelpunkt:x@example.invalid"])
        self.assertEqual([p["token"] for p in made], ["owner", "zed", "x"])
        self.assertEqual(made[2]["name"], "Name: mit Doppelpunkt")
        self.assertEqual(made[0]["role"], "owner")
        for bad, said in (
            ("agent:A:a@example.invalid", "agent"),
            ("owner:Zweite:o@example.invalid", "twice"),
            ("zed:Zed:keine-adresse", "e-mail"),
        ):
            with self.assertRaises(persons.PersonsError) as raised:
                persons.for_new_store([bad])
            self.assertIn(said, str(raised.exception))


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class WithoutListTest(PersonsTest):
    """A store without persons.json: as before, byte for byte."""

    def make_store(self) -> Path:
        root = fixture_sets.build(self.where / "store")
        ids = self.where / "ids.txt"
        ids.write_text("S-1\n", encoding="utf-8")
        code, out = run_cli(["--store", str(root), "import-files", "--ids-file", str(ids), "--write"])
        self.assertEqual(code, 0, out)
        return root

    def test_no_list_signs_reads_and_checks_as_before(self):
        root = self.make_store()
        self.assertIsNone(persons.load(root))
        raw = Path(import_files.__file__).with_name("schema.sql").read_text(encoding="utf-8")
        # The file writes `owner` where the owner token stands; the suite's token is mz.
        expected = raw.replace("'owner+llm'", "'mz+llm'").replace("'owner'", "'mz'")
        self.assertEqual(import_files.schema_sql(), expected)
        persons.use(root)
        self.assertEqual(
            store_module.dolt_author(root), "Aussagewerk door <aussagewerk-tests@example.invalid>"
        )
        self.assertEqual(presenter.author_words()["mz"], "mz — Owner formuliert")
        self.assertEqual(set(presenter.author_words()), {"mz", "llm", "mz+llm"})
        self.assertEqual(list(lists.proposed_words())[:2], ["mz", "mz_question"])
        self.assertEqual(waiting_wordings.known_by_values(), ("mz", "agent"))
        self.assertEqual(pages.statement_state({"status": "attested", "author": "mz"}), "attested")
        code, out = run_cli(["--store", str(root), "statement", "show", "S-1", "--json"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("author_name", out)

    def test_the_dump_commit_keeps_the_doors_author(self):
        root = self.make_store()
        store_module.git(root, ["init", "-q"])
        store_module.git(root, ["config", "user.name", "Test"])
        store_module.git(root, ["config", "user.email", "test@example.invalid"])
        code, out = ingest(root, "mz", passage("Ein neuer Satz ohne Liste."))
        self.assertEqual(code, 0, out)
        log = store_module.git(root, ["log", "-1", "--format=%an <%ae>"]).stdout.strip()
        self.assertEqual(log, store_module.GIT_AUTHOR)
        dolt = store_module.dolt_rows(root, "SELECT committer FROM dolt_log LIMIT 1", ("committer",))
        self.assertEqual(dolt[0]["committer"], store_module.DOLT_NAME)

    def test_as_is_only_the_owner_without_a_list(self):
        root = self.make_store()
        code, _ = run_cli(["--store", str(root), "--as", "mz", "notes"])
        self.assertEqual(code, 0)
        code, out = run_cli(["--store", str(root), "--as", "zed", "notes"])
        self.assertEqual(code, 1)
        self.assertIn("persons.json does not exist", out)


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class CoAuthorTest(PersonsTest):
    def setUp(self):
        super().setUp()
        invented_profile.use_profile(LEGAL)
        self.root = self.where / "aussagewerk"
        code, out = run_cli(["--store", str(self.root), "create", "--co-author", ZED, "--write"])
        self.assertEqual(code, 0, out)

    def test_create_writes_the_list_and_every_token_into_the_checks(self):
        listed = json.loads((self.root / "persons.json").read_text(encoding="utf-8"))["persons"]
        self.assertEqual([(p["token"], p["role"]) for p in listed], [("owner", "owner"), ("zed", "co-author")])
        ddl = store_module.create_table_ddl(self.root, "statements")
        for value in ("'owner'", "'zed'", "'owner+llm'", "'zed+llm'", "'agent'", "'extraction'"):
            self.assertIn(value, ddl)
        self.assertIn("'zed'", store_module.create_table_ddl(self.root, "segmentations"))
        self.assertIn("persons.json", store_module.git(self.root, ["ls-files"]).stdout)

    def test_the_co_author_enters_straight_in_signed_with_his_name(self):
        persons.use(self.root, "zed")
        code, out = ingest(self.root, "zed", passage("Die Frist beginnt mit dem Zugang."))
        self.assertEqual(code, 0, out)
        persons.use(self.root)
        code, out = ingest(self.root, "owner", passage("Der Bescheid ging am Montag zu."))
        self.assertEqual(code, 0, out)
        rows = store_module.dolt_rows(
            self.root, "SELECT `id`, `status`, `entered_by`, `statement_author` FROM statements ORDER BY id",
            ("id", "status", "entered_by", "statement_author"),
        )
        self.assertEqual(rows, [
            {"id": "S-1", "status": "attested", "entered_by": "zed", "statement_author": "zed"},
            {"id": "S-2", "status": "attested", "entered_by": "owner", "statement_author": "owner"},
        ])
        dolt = store_module.dolt_rows(
            self.root, "SELECT `committer`, `email` FROM dolt_log LIMIT 2", ("committer", "email")
        )
        self.assertEqual(dolt, [
            {"committer": "Erika Probe", "email": "erika@example.invalid"},
            {"committer": "Zed Mitautor", "email": "zed@example.invalid"},
        ])
        git = store_module.git(self.root, ["log", "-2", "--format=%an <%ae>|%s"]).stdout.splitlines()
        self.assertEqual(git[1].split("|")[0], "Zed Mitautor <zed@example.invalid>")
        self.assertTrue(git[1].split("|")[1].startswith("dump after act: ingest: 1 statements by zed"))
        self.assertEqual(git[0].split("|")[0], "Erika Probe <erika@example.invalid>")

        code, out = run_cli(["--store", str(self.root), "statement", "show", "S-1"])
        self.assertIn("author: zed — Zed Mitautor formuliert", out)
        code, out = run_cli(["--store", str(self.root), "statement", "show", "S-1", "--json"])
        self.assertEqual(json.loads(out)["nodes"][0]["author_name"], "Zed Mitautor")

        persons.use(self.root)
        self.assertEqual(pages.statement_state({"status": "attested", "author": "zed"}), "attested, von Zed Mitautor")
        self.assertEqual(pages.statement_state({"status": "attested", "author": "owner"}), "attested, von dir")
        fassung = {"wording": 2, "by": "zed", "where": "thread", "at": "2026-10-12T10:00:00Z"}
        self.assertIn("von Zed Mitautor", pages.describe_fassung(fassung))
        self.assertEqual(lists.proposed_words()["zed"], "Vorschlag von Zed Mitautor")
        self.assertEqual(lists.proposed_words()["owner"], "dein Vorschlag")

    def test_as_names_the_person_and_refuses_anyone_else(self):
        code, out = run_cli(["--store", str(self.root), "--as", "nobody", "notes"])
        self.assertEqual(code, 1)
        self.assertIn("not a person of", out)
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--store", str(self.root), "--as", "zed", "ingest", "--help"])
        self.assertIn("{agent,zed}", out.getvalue())
        persons.use(self.root, "zed")
        args = argparse.Namespace(by="zed", answers="beside")
        with self.assertRaises(store_module.StoreError) as raised:
            ingest_module.read_say_so(self.root, self.root / "waiting" / "x.md", args)
        self.assertIn("co-author does not run it", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
