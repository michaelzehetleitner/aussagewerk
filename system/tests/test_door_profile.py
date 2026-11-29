"""The profile (Contract F, F.3, F.3.1, F.4): what the Aussagewerk takes from it.

Every value here is invented.  Each test writes its own profile into a fresh
data folder (invented_profile.use_profile) and goes back to the suite's one
afterwards.
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
import invented_profile  # noqa: E402
from door import cli, import_files, index, lists, presenter, profile  # noqa: E402
from door import ingest as ingest_module  # noqa: E402
from door import store as store_module  # noqa: E402
from door import waiting_submission, waiting_wordings  # noqa: E402
from werkbank import entry, pages  # noqa: E402

DOLT_THERE = shutil.which(store_module.DOLT) is not None

ANNA = """\
[person]
name = "Anna"
email = "anna@example.invalid"
owner_token = "owner"
favourite_colour = "green"

[paths]
aussagewerk_store = "aussagen"
cache = "~/zwischen"

[services]
door_port = 9101
viewer_port = 9102
werkbank_port = 9103

[features]
embeddings = "off"

[library]
store = "ignored here"
"""


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(invented_profile.restore)

    def use(self, text):
        return invented_profile.use_profile(text)


class PrecedenceTest(ProfileTest):
    def test_the_profile_gives_the_store_relative_to_the_data_folder(self):
        data = self.use(ANNA)
        self.assertEqual(store_module.default_store_root(), data / "aussagen")

    def test_the_environment_beats_the_profile(self):
        self.use(ANNA)
        with mock.patch.dict(os.environ, {profile.STORE_ENV: "/elsewhere/store"}):
            self.assertEqual(store_module.default_store_root(), Path("/elsewhere/store"))

    def test_the_flag_beats_the_environment(self):
        self.use(ANNA)
        with mock.patch.dict(os.environ, {profile.STORE_ENV: "/elsewhere/store"}):
            args = cli.build_parser().parse_args(["--store", "/flag/store", "ask", "wort"])
        self.assertEqual(args.store, Path("/flag/store"))

    def test_a_profile_without_paths_takes_the_data_folder_default(self):
        data = self.use('[person]\nname = "Anna"\n')
        self.assertEqual(store_module.default_store_root(), data / "aussagewerk")
        self.assertEqual(profile.cache_dir(), data / "cache" / "aussagewerk")
        self.assertEqual(profile.embeddings(), "off")

    def test_without_profile_the_default_store_stays_in_the_private_data_folder(self):
        data = self.use(None)
        err = io.StringIO()
        with redirect_stderr(err):
            first = store_module.default_store_root()
            second = store_module.default_store_root()
        self.assertEqual(first, data / "aussagewerk")
        self.assertEqual(second, first)
        self.assertEqual(err.getvalue(), "")
        self.assertFalse(first.exists())

    def test_a_profile_store_inside_the_application_checkout_is_refused(self):
        self.use('[paths]\naussagewerk_store = "' + str(profile.REPOSITORY / "stores") + '"\n')
        with self.assertRaises(profile.ProfileError):
            profile.store_root()

    def test_an_environment_store_inside_the_application_checkout_is_refused(self):
        self.use(ANNA)
        with mock.patch.dict(os.environ, {profile.STORE_ENV: str(profile.REPOSITORY / "stores")}):
            with self.assertRaises(profile.ProfileError):
                profile.store_root()

    def test_the_cli_resolves_the_store_only_when_no_flag_is_given(self):
        data = self.use(ANNA)
        seen = []
        with mock.patch("door.ask.run", side_effect=lambda args: seen.append(args.store) or 0):
            self.assertEqual(cli.main(["ask", "wort"]), 0)
        self.assertEqual(seen, [data / "aussagen"])

    def test_tilde_is_expanded_and_unknown_keys_are_ignored(self):
        self.use(ANNA)
        self.assertEqual(profile.cache_dir(), Path("~/zwischen/aussagewerk").expanduser())
        self.assertEqual(profile.owner_token(), "owner")

    def test_ports_from_the_profile_and_generic_ones_without(self):
        self.use(ANNA)
        self.assertEqual(waiting_submission.default_werkbank_url(), "http://127.0.0.1:9103")
        from belegwerk_client import door_url

        self.assertEqual(door_url(), "http://127.0.0.1:9101/mcp")
        self.use('[person]\nname = "Anna"\n')
        self.assertEqual(waiting_submission.default_werkbank_url(), "http://127.0.0.1:8796")
        self.assertEqual(door_url(), "http://127.0.0.1:8765/mcp")

    def test_a_broken_profile_is_named(self):
        data = self.use("[person\n")
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli.main(["ask", "wort"]), 1)
        self.assertIn(str(data / "profile.toml"), err.getvalue())


class PersonTest(ProfileTest):
    def test_no_email_no_commit_author(self):
        self.use('[person]\nname = "Anna"\nowner_token = "owner"\n')
        with self.assertRaises(store_module.StoreError) as raised:
            store_module.dolt_author()
        self.assertIn("person.email", str(raised.exception))

    def test_the_author_is_the_door_at_the_profiles_address(self):
        self.use(ANNA)
        self.assertEqual(store_module.dolt_author(), "Aussagewerk door <anna@example.invalid>")

    def test_a_missing_name_is_named(self):
        self.use('[person]\nemail = "anna@example.invalid"\n')
        with self.assertRaises(store_module.StoreError) as raised:
            store_module.owner_name()
        self.assertIn("person.name", str(raised.exception))

    def test_the_owner_token_defaults_to_owner_and_is_checked(self):
        self.use('[person]\nname = "Anna"\n')
        self.assertEqual(store_module.owner_token(), "owner")
        self.use('[person]\nowner_token = "x\'); DROP"\n')
        with self.assertRaises(store_module.StoreError):
            store_module.owner_token()

    def test_labels_name_the_person(self):
        self.use(ANNA)
        words = presenter.author_words()
        self.assertEqual(words["owner"], "owner — Anna formuliert")
        self.assertEqual(words["owner+llm"], "owner+llm — Annas Entwurf, vom Modell vervollständigt")
        self.assertNotIn("mz", words)
        self.assertEqual(profile.genitive("Hans"), "Hans’")
        self.assertEqual(profile.genitive("Owner"), "Owners")

    def test_the_werkbank_writes_the_owner_token_and_name_into_the_waiting_room(self):
        self.use(ANNA)
        record = {"text": "Ein Satz.", "text_lang": "de", "belege": []}
        request = entry.list_request(record, datetime(2026, 10, 11, 9, 30), [])
        draft = request["records"][0]
        self.assertEqual(draft["proposed"], "owner")
        self.assertIn("Annas Satz", draft["assessment"])
        self.assertIn("auf Annas Klick", request["context"])
        self.assertNotIn("Owner", draft["assessment"] + request["context"])
        self.assertEqual(waiting_wordings.first_by(draft), "owner")
        self.assertEqual(waiting_wordings.by_values(), ("owner", "agent"))
        self.assertIn("owner_question", lists.proposed_words())
        self.assertNotIn("mz", lists.proposed_words())
        self.assertIn('data-owner="owner"', pages.page("t", "", list_name="l.md"))
        self.assertEqual(
            pages.describe_fassung({"wording": 2, "by": "owner"}).split(" · ")[1], "von dir"
        )

    def test_the_door_offers_the_owner_token_and_not_mz(self):
        self.use(ANNA)
        parser = cli.build_parser()
        args = parser.parse_args(["ingest", "x.jsonl", "--by", "owner"])
        self.assertEqual(args.by, "owner")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["ingest", "x.jsonl", "--by", "mz"])


class EmbeddingsTest(ProfileTest):
    def test_ollama_keeps_lexical_operations_and_uses_only_local_embeddings(self):
        self.use(ANNA.replace('embeddings = "off"', 'embeddings = "ollama"'))
        self.assertEqual(profile.embeddings(), "ollama")
        root = Path(tempfile.mkdtemp(prefix="aussagewerk-local-store-"))
        self.addCleanup(shutil.rmtree, root, True)
        import fixture_store

        fixture_store.build(root)
        from test_door_index import fake_embedder

        with mock.patch.object(index, "api_key", side_effect=AssertionError("no remote key")), \
                mock.patch.object(index.local_embeddings, "embed_local_texts",
                                  side_effect=lambda texts, **kwargs: fake_embedder(texts)):
            for command in (["ask", "Sollwert", "--mode", "lexical"], ["index", "--no-embed"]):
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(cli.main(["--store", str(root)] + command), 0, command)
            for command in (["index"], ["ask", "Sollwert", "--mode", "semantic"],
                            ["ask", "Sollwert", "--mode", "hybrid"]):
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(cli.main(["--store", str(root)] + command), 0, command)

    def test_off_refuses_the_meaning_side_and_keeps_the_words(self):
        self.use(ANNA)
        root = Path(tempfile.mkdtemp(prefix="aussagewerk-store-"))
        self.addCleanup(shutil.rmtree, root, True)
        import fixture_store

        fixture_store.build(root)
        for command in (["ask", "Sollwert", "--mode", "semantic"],
                        ["ask", "Sollwert", "--mode", "hybrid"],
                        ["index"]):
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                self.assertEqual(cli.main(["--store", str(root)] + command), 1, command)
            self.assertIn('features.embeddings = "off"', err.getvalue())
        for command in (["ask", "Sollwert"], ["ask", "Sollwert", "--mode", "lexical"],
                        ["index", "--no-embed"]):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["--store", str(root)] + command), 0, command)

    def test_the_key_comes_only_from_the_environment_or_private_credentials(self):
        data = self.use(ANNA)
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "from-env"}):
            self.assertEqual(index.api_key(), "from-env")
        (data / "credentials").mkdir()
        (data / "credentials" / "openai.env").write_text("OPENAI_API_KEY=from-data\n")
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            self.assertEqual(index.api_key(), "from-data")
            (data / "credentials" / "openai.env").unlink()
            old = Path(tempfile.mkdtemp(prefix="aussagewerk-repo-"))
            self.addCleanup(shutil.rmtree, old, True)
            (old / ".env").write_text("OPENAI_API_KEY=from-old\n")
            with mock.patch.object(index, "repository_root", return_value=old):
                with self.assertRaises(store_module.StoreError):
                    index.api_key()



@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class NewStoreTest(ProfileTest):
    """A store made under Anna's profile: her token in its checks and rows."""

    def make_store(self) -> Path:
        self.use(ANNA)
        where = Path(tempfile.mkdtemp(prefix="aussagewerk-new-"))
        self.addCleanup(shutil.rmtree, where, True)
        root = fixture_sets.build(where / "store")
        ids = where / "ids.txt"
        ids.write_text("S-1\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli.main(["--store", str(root), "import-files", "--ids-file", str(ids), "--write"])
        self.assertEqual(code, 0)
        return root

    def ingest(self, root: Path, by: str) -> tuple[int, str]:
        source = root.parent / "probe.jsonl"
        source.write_text(store_module.dump_jsonl([{
            "text": "Ein neuer Satz der Inhaberin.",
            "text_lang": "de",
            "kind": "definition",
            "belege": [fixture_sets.beleg("doc_one", fixture_sets.QUOTE_ONE, "Werk")],
        }]), encoding="utf-8")
        args = argparse.Namespace(
            store=root, file=source, by=by, label="probe", write=True, json=False
        )
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = ingest_module.run(args, door=fixture_sets.FakeDoor())
        return code, out.getvalue()

    def test_the_schema_carries_the_owner_token(self):
        self.use(ANNA)
        sql = import_files.schema_sql()
        self.assertIn("'owner', 'llm', 'owner+llm'", sql)
        self.assertNotIn("'mz'", sql)
        root = self.make_store()
        ddl = store_module.create_table_ddl(root, "statements")
        self.assertIn("'owner+llm'", ddl)
        self.assertNotIn("'mz'", ddl)
        log = store_module.dolt_rows(root, "SELECT `email` FROM `dolt_log` LIMIT 1", ("email",))
        self.assertEqual(log[0]["email"], "anna@example.invalid")

    def test_an_entry_by_the_owner_is_stored_with_her_token(self):
        root = self.make_store()
        code, text = self.ingest(root, "owner")
        self.assertEqual(code, 0, text)
        rows = store_module.dolt_rows(
            root,
            "SELECT `entered_by`, `statement_author`, `status` FROM `statements` "
            "WHERE `text` = 'Ein neuer Satz der Inhaberin.'",
            ("entered_by", "statement_author", "status"),
        )
        self.assertEqual(rows, [
            {"entered_by": "owner", "statement_author": "owner", "status": "attested"}
        ])
        log = store_module.dolt_rows(
            root, "SELECT `committer`, `email` FROM `dolt_log` LIMIT 1", ("committer", "email")
        )
        self.assertEqual(log[0], {"committer": "Aussagewerk door", "email": "anna@example.invalid"})

    def test_without_an_email_nothing_is_written(self):
        root = self.make_store()
        before = store_module.dolt_head(root)
        self.use('[person]\nname = "Anna"\nowner_token = "owner"\n')
        with self.assertRaises(store_module.StoreError) as raised:
            self.ingest(root, "owner")
        self.assertIn("person.email", str(raised.exception))
        self.assertEqual(store_module.dolt_head(root), before)
        status = store_module.dolt(root, ["status"]).stdout
        self.assertIn("nothing to commit", status)

    def test_a_store_made_for_another_token_is_refused(self):
        root = self.make_store()
        self.use('[person]\nname = "Zed"\nemail = "zed@example.invalid"\nowner_token = "zed"\n')
        with self.assertRaises(store_module.StoreError) as raised:
            store_module.ensure_statement_columns(root)
        self.assertIn("person.owner_token", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
