"""A new, empty store per domain variant (door/create.py, door/domains.py) and
the brief by variant (door/instructions.py).

Every value is invented: the profiles are written into fresh data folders
(invented_profile.use_profile), the stores into temporary folders, the
Belegwerk is the fixture door.
"""

from __future__ import annotations

import argparse
import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
import invented_profile  # noqa: E402
from door import belege_view, cli, domains, import_files, instructions  # noqa: E402
from door import ingest as ingest_module  # noqa: E402
from door import store as store_module  # noqa: E402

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

RESEARCH = LEGAL.replace('variant = "legal"', 'variant = "research"')


class PapersDoor(fixture_sets.FakeDoor):
    """The fixture Belegwerk, also naming its documents as papers() does."""

    PAPERS = {"doc_one": {"doc_id": "doc_one", "title": "Bescheid vom 3. Mai.pdf",
                          "authors": [], "year": None}}

    def call(self, tool: str, **args):
        if tool != "papers":
            return super().call(tool, **args)
        self.calls.append((tool, dict(args)))
        return {"papers": [self.PAPERS[d] for d in args.get("doc_ids") or [] if d in self.PAPERS]}


def run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class VariantTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(invented_profile.restore)
        self.where = Path(tempfile.mkdtemp(prefix="aussagewerk-create-"))
        self.addCleanup(shutil.rmtree, self.where, True)

    def use(self, text: str) -> None:
        invented_profile.use_profile(text)


class SchemaTest(VariantTest):
    def test_research_is_todays_schema_sql_and_its_template_agrees(self):
        raw = (Path(import_files.__file__).with_name("schema.sql")).read_text(encoding="utf-8")
        # The file writes `owner` where the owner token stands; the suite's token is mz.
        expected = raw.replace("'owner+llm'", "'mz+llm'").replace("'owner'", "'mz'")
        self.assertNotEqual(expected, raw)
        self.assertEqual(import_files.schema_sql(), expected)
        self.assertEqual(import_files.schema_sql("research"), expected)
        # The research template's kinds and link types are schema.sql's own:
        # narrowing by them changes nothing but line breaks.
        narrowed = domains.narrow(raw, domains.template("research"))
        self.assertEqual(" ".join(narrowed.split()), " ".join(raw.split()))

    def test_legal_admits_no_kind_and_only_the_statement_beleg(self):
        self.use(LEGAL)
        sql = import_files.schema_sql("legal")
        self.assertIn("CHECK (\n    `kind` IS NULL\n  )", sql)
        self.assertIn("`type` IN ('supports')", sql)
        self.assertIn("'owner', 'llm', 'owner+llm'", sql)
        self.assertNotIn("'definition'", sql)
        self.assertNotIn("'mz'", sql)

    def test_the_legal_template_keeps_wording_and_belege_only(self):
        schema = domains.template("legal")
        self.assertEqual(schema["domain"], "legal")
        statement = schema["record_types"]["statement"]
        self.assertEqual(domains.vocabulary(schema, "kind"), [])
        self.assertEqual(domains.vocabulary(schema, "statement_link_type"), ["supports"])
        for gone in ("relation_type", "relevance", "confidence", "composition", "sign"):
            self.assertNotIn(gone, statement["vocab"])
        for gone in ("kind", "relation", "terms", "frage", "relevance", "confidence"):
            self.assertNotIn(gone, statement["fields"])

    def test_an_unknown_variant_is_named(self):
        self.use(LEGAL.replace('"legal"', '"kanzlei"'))
        code, _, err = run_cli(["instructions"])
        self.assertEqual(code, 1)
        self.assertIn("domain.variant", err)


class BriefTest(VariantTest):
    def test_the_research_brief_is_the_file_unchanged(self):
        self.use(RESEARCH)
        code, out, _ = run_cli(["instructions"])
        self.assertEqual(code, 0)
        self.assertEqual(out, instructions.BRIEF_PATH.read_text(encoding="utf-8"))
        self.assertTrue(out.startswith("brief version 9"))

    def test_a_legal_profile_gets_the_legal_brief(self):
        self.use(LEGAL)
        code, out, _ = run_cli(["instructions"])
        self.assertEqual(code, 0)
        self.assertEqual(out, instructions.BRIEF_PATHS["legal"].read_text(encoding="utf-8"))
        for phrase in (
            "Wortlaut und ihren Belegen", "cite", "supports", "waiting submit",
            "„Eintragen“", "Ein Agent klickt dort nie", "kein `kind`",
        ):
            self.assertIn(phrase, out)
        for word in ("Example", "zurich", "--also", "Literatur", "literature", "Owner", "semantic"):
            self.assertNotIn(word, out)

    def test_the_flag_beats_the_profile_and_sections_are_german(self):
        self.use(RESEARCH)
        code, out, _ = run_cli(["instructions", "--variant", "legal", "--section", "belege"])
        self.assertEqual(code, 0)
        self.assertIn("`cite`", out)
        self.assertEqual(
            list(instructions.sections("legal")),
            ["version", "zuerst", "belege", "vorschlagen", "eintragen", "mitautoren", "lesen",
             "aufruf"],
        )


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class CreateTest(VariantTest):
    def create(self, root: Path, *extra: str) -> tuple[int, str]:
        code, out, err = run_cli(["--store", str(root), "create", "--write", *extra])
        return code, out + err

    def test_a_legal_store_is_empty_with_the_legal_checks_and_owner(self):
        self.use(LEGAL)
        root = self.where / "aussagewerk"
        code, out = self.create(root)
        self.assertEqual(code, 0, out)
        self.assertEqual(
            (root / "schema.json").read_text(encoding="utf-8"), domains.template_text("legal")
        )
        statements = store_module.create_table_ddl(root, "statements")
        self.assertIn("(`kind` is null)", statements.lower().replace("\n", ""))
        self.assertNotIn("'definition'", statements)
        self.assertIn("'owner+llm'", statements)
        self.assertNotIn("'mz'", statements)
        self.assertIn("'supports'", store_module.create_table_ddl(root, "statement_links"))
        self.assertNotIn("'qualifies'", store_module.create_table_ddl(root, "statement_links"))
        self.assertEqual(store_module.dolt_rows(root, "SELECT COUNT(*) AS n FROM statements"), [{"n": 0}])
        log = store_module.dolt_rows(root, "SELECT `email`, `message` FROM `dolt_log`", ("email", "message"))
        self.assertEqual(len(log), 2)  # dolt init's own commit, then the schema
        self.assertEqual(log[0]["email"], "erika@example.invalid")
        git_log = store_module.git(root, ["log", "--format=%ae %s"]).stdout.splitlines()
        self.assertEqual(len(git_log), 1)
        self.assertTrue(git_log[0].startswith("erika@example.invalid create: new empty store"))
        self.assertEqual(store_module.git(root, ["status", "--porcelain"]).stdout, "")
        self.assertEqual(store_module.git_repository(root), root.resolve())
        for folder in ("waiting", "harvested", "checks"):
            self.assertTrue((root / folder).is_dir())

    def test_a_research_store_has_todays_schema(self):
        self.use(RESEARCH)
        root = self.where / "forschung"
        code, out = self.create(root)
        self.assertEqual(code, 0, out)
        self.assertEqual(
            (root / "schema.json").read_bytes(),
            (domains.TEMPLATES / "research.schema.json").read_bytes(),
        )
        statements = store_module.create_table_ddl(root, "statements")
        for kind in ("definition", "classification", "causal", "probabilistic", "condition", "item"):
            self.assertIn(f"'{kind}'", statements)
        links = store_module.create_table_ddl(root, "statement_links")
        for link in ("supports", "qualifies", "contradicts", "derived_from"):
            self.assertIn(f"'{link}'", links)

    def test_a_folder_that_holds_anything_is_refused_and_left_alone(self):
        self.use(LEGAL)
        root = self.where / "voll"
        root.mkdir()
        (root / "notiz.txt").write_text("schon da\n", encoding="utf-8")
        code, out = self.create(root)
        self.assertEqual(code, 1)
        self.assertIn("is not empty", out)
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["notiz.txt"])
        afile = self.where / "datei"
        afile.write_text("x", encoding="utf-8")
        code, out = self.create(afile)
        self.assertEqual(code, 1)
        self.assertIn("is not a folder", out)

    def test_without_an_email_nothing_is_made(self):
        self.use(LEGAL.replace('email = "erika@example.invalid"\n', ""))
        root = self.where / "ohne"
        code, out = self.create(root)
        self.assertEqual(code, 1)
        self.assertIn("person.email", out)
        self.assertFalse(root.exists())

    def test_a_dry_run_makes_nothing(self):
        self.use(LEGAL)
        root = self.where / "trocken"
        code, out, _ = run_cli(["--store", str(root), "create"])
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN", out)
        self.assertFalse(root.exists())


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class LegalStatementTest(VariantTest):
    """In a legal store a statement is its wording and its Belege."""

    def setUp(self):
        super().setUp()
        self.use(LEGAL)
        self.root = self.where / "aussagewerk"
        code, out, err = run_cli(["--store", str(self.root), "create", "--write"])
        self.assertEqual(code, 0, out + err)

    def ingest(self, record: dict) -> tuple[int, str]:
        source = self.where / "probe.jsonl"
        source.write_text(store_module.dump_jsonl([record]), encoding="utf-8")
        args = argparse.Namespace(
            store=self.root, file=source, by="owner", label="probe", write=True, json=False
        )
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = ingest_module.run(args, door=PapersDoor())
        return code, out.getvalue()

    def test_a_derived_work_is_the_document_title_without_author_or_year(self):
        beleg = fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "x")
        del beleg["work"]
        code, out = self.ingest({"text": "Der Bescheid nennt die Frist.", "belege": [beleg]})
        self.assertEqual(code, 0, out)
        rows = store_module.dolt_rows(self.root, "SELECT `work` FROM `belege`", ("work",))
        self.assertEqual(rows, [{"work": "Bescheid vom 3. Mai.pdf"}])
        code, shown, _ = run_cli(["--store", str(self.root), "statement", "show", "S-1"])
        self.assertIn("Beleg: Bescheid vom 3. Mai.pdf", shown)
        self.assertNotIn("o. V.", shown + out)
        self.assertNotIn("o. J.", shown + out)

    def test_the_label_falls_back_to_the_doc_id_and_research_keeps_its_form(self):
        untitled = {"doc_id": "doc_x", "title": "", "authors": [], "year": None}
        self.assertEqual(ingest_module.work_from_paper(untitled, "legal"), "doc_x")
        self.assertEqual(ingest_module.work_from_paper(dict(untitled, title="T"), "research"), "o. V. (o. J.). T")
        door = PapersDoor()
        self.assertEqual(
            belege_view.library_work(door, "doc_one", {}, domains.of_store(self.root)),
            "Bescheid vom 3. Mai.pdf",
        )

    def test_a_passage_and_another_statement_are_belege(self):
        code, out = self.ingest({
            "text": "Die Frist beginnt mit dem Zugang des Bescheids.",
            "belege": [fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "Bescheid")],
        })
        self.assertEqual(code, 0, out)
        code, out = self.ingest({
            "text": "Der Widerspruch war fristgerecht.",
            "supports": ["S-1"],
        })
        self.assertEqual(code, 0, out)
        rows = store_module.dolt_rows(
            self.root, "SELECT `id`, `status`, `kind` FROM `statements` ORDER BY `id`",
            ("id", "status", "kind"),
        )
        self.assertEqual(rows, [
            {"id": "S-1", "status": "attested", "kind": None},
            {"id": "S-2", "status": "attested", "kind": None},
        ])
        code, out, _ = run_cli(["--store", str(self.root), "statement", "show", "S-2"])
        self.assertEqual(code, 0)
        self.assertIn("gestützt durch", out)
        self.assertIn("S-1", out)
        git_log = store_module.git(self.root, ["log", "--format=%s"]).stdout.splitlines()
        self.assertEqual(len(git_log), 3)  # create, then one dump commit per act
        self.assertTrue(git_log[0].startswith("dump after act: ingest"))

    def test_a_kind_or_a_derivation_is_refused_and_nothing_is_written(self):
        before = store_module.dolt_head(self.root)
        beleg = fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "Bescheid")
        code, out = self.ingest({"text": "Ein Satz mit Art.", "kind": "definition", "belege": [beleg]})
        self.assertNotEqual(code, 0)
        self.assertIn("keeps no kind", out)
        code, out = self.ingest({
            "text": "Ein abgeleiteter Satz.", "belege": [beleg],
            "derived_from": ["S-9"], "derivation": "folgt",
        })
        self.assertNotEqual(code, 0)
        self.assertIn("no derived statements", out)
        self.assertEqual(store_module.dolt_head(self.root), before)
        with self.assertRaises(store_module.StoreError):
            store_module.dolt_script(
                self.root,
                "INSERT INTO statements (id, text, status, kind) "
                "VALUES ('S-99', 'x', 'proposed', 'definition');",
            )


if __name__ == "__main__":
    unittest.main()
