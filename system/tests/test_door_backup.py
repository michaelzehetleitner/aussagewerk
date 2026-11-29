"""The backup after every act: the SQL dump, its commit, the push .

Two copies, both of them mirrors and neither of them authority: a plain SQL
dump committed into the repository, in a private data repository, and the
database's own history pushed to a Dolt remote in a folder the owner chooses
(for example a synchronised cloud folder).  L6: "a copy of
it or a push to a backup remote is the backup".

What these tests hold to:

  * the dump is there after an act, and two dumps of the same state are byte
    for byte the same — a mirror that changed on its own would commit noise
    after every act and hide the one diff that matters;
  * one act, one dump commit, and that commit touches the dump and nothing
    else, whatever else lies staged in the repository;
  * the push reaches a `file://` remote whose path contains a space (the
    invented "Garden Backups"), and a clone of it holds the same rows;
  * every failure — no remote, an unreachable remote — is a line and nothing
    more.  When the backup runs, the act is already committed in Dolt: a
    backup that could refuse an act would be worse than no backup.

A temporary git repository holds the store, so the commit path is the real
one.  They skip cleanly where the dolt binary is not installed.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_sets  # noqa: E402
import test_door_dolt_write as write_tests  # noqa: E402  (the module, so its cases are not re-collected)
from door import cli  # noqa: E402
from door import ingest as ingest_module  # noqa: E402
from door import store as store_module  # noqa: E402

DOLT_THERE = shutil.which(store_module.DOLT) is not None

# An invented backup path contains a space.
# The space is the point: a `file://` URL takes it unencoded, and every test
# here goes through a path that has one.
REMOTE_DIRECTORY = "Garden Backups"


def git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git"] + list(args), cwd=str(where), capture_output=True, text=True
    )
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr or done.stdout}"
    return done.stdout


@unittest.skipUnless(DOLT_THERE, f"no dolt binary at {store_module.DOLT}")
class BackupTest(unittest.TestCase):
    """One imported database, copied into a fresh temporary repository per test."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        master = fixture_sets.build(Path(cls.tmp.name) / "master")
        ids_file = Path(cls.tmp.name) / "ids.txt"
        ids_file.write_text("\n".join(write_tests.ALL_IDS) + "\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(
                ["--store", str(master), "import-files", "--ids-file", str(ids_file), "--write"]
            )
        assert code == 0, out.getvalue() + err.getvalue()
        cls.master = master
        # The import ran outside every repository, so its backup could only
        # dump.  That the dump is there at all is the first thing proved.
        assert store_module.dump_file(master).is_file(), err.getvalue()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.where = tempfile.TemporaryDirectory()
        self.addCleanup(self.where.cleanup)
        self.repo = Path(self.where.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "Testlauf")
        git(self.repo, "config", "user.email", "test@example.invalid")
        (self.repo / ".gitignore").write_text("stores/db/\n", encoding="utf-8")
        (self.repo / "andere.txt").write_text("etwas anderes\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "der Anfang")

        self.root = self.repo / "stores"
        shutil.copytree(self.master, self.root)
        # The copied dump is the baseline: committed and current, so every
        # commit counted below belongs to an act of this test.
        git(self.repo, "add", "--", "stores/aussagewerk.sql")
        git(self.repo, "commit", "-qm", "der Ausgangs-Dump")

    # -- the store and the repository

    def rows(self, query: str, columns=None) -> list:
        return store_module.dolt_rows(self.root, query, columns)

    def counts(self, root: Path | None = None) -> dict:
        root = self.root if root is None else root
        return {
            table: store_module.dolt_rows(
                root, f"SELECT COUNT(*) AS `n` FROM `{table}`", ("n",)
            )[0]["n"]
            for table in (
                "statements",
                "belege",
                "statement_terms",
                "terms",
                "rulings",
                "sittings",
                "negative_findings",
            )
        }

    def commits(self) -> list[str]:
        return git(self.repo, "log", "--format=%H").split()

    def files_of(self, commit: str) -> list[str]:
        return git(self.repo, "show", "--format=", "--name-only", commit).split()

    def dump_bytes(self) -> bytes:
        return store_module.dump_file(self.root).read_bytes()

    # -- the acts

    def ingest(self, text: str, doc: str = "doc_one", quote: str = None, label: str = "probe"):
        """One real act of the door: an ingestion, written and committed."""
        quote = quote or fixture_sets.QUOTE_ONE
        source = Path(self.where.name) / f"{label}.jsonl"
        source.write_text(
            store_module.dump_jsonl(
                [write_tests.ingestion_line(text, doc, quote, "Werk Neu")]
            ),
            encoding="utf-8",
        )
        args = argparse.Namespace(
            store=self.root, file=source, by="agent", label=label, write=True, json=False
        )
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ingest_module.run(args, door=write_tests.VerifyingDoor())
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return err.getvalue()

    def act(self, message: str, script: str = None):
        """The bare act, for the tests that count what an act costs."""
        script = script or (
            f"UPDATE `statements` SET `agent_note` = {store_module.sql_literal(message)} "
            "WHERE `id` = 'K-1';"
        )
        err = io.StringIO()
        with redirect_stderr(err):
            store_module.dolt_act(self.root, script, message)
        return err.getvalue()

    def remote_path(self) -> Path:
        return Path(self.where.name) / REMOTE_DIRECTORY / "aussagewerk-db"

    def backup_command(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.root), "backup", *argv])
        return code, out.getvalue(), err.getvalue()


# --- the dump ----------------------------------------------------------------


class DumpTest(BackupTest):
    def test_an_act_leaves_a_dump_of_the_store_beside_the_database(self):
        self.ingest("Eine ganz neue Aussage über Sicherheit.")
        dump = store_module.dump_file(self.root)
        self.assertTrue(dump.is_file())
        self.assertEqual(dump.parent, self.root)
        self.assertEqual(dump.name, "aussagewerk.sql")
        text = dump.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("CREATE DATABASE IF NOT EXISTS `db`"))
        self.assertIn("CREATE TABLE `statements`", text)
        self.assertIn("Eine ganz neue Aussage über Sicherheit.", text)

    def test_the_dump_is_not_written_executable(self):
        self.ingest("Eine Aussage, deren Dump keine Datei zum Ausführen ist.")
        mode = os.stat(store_module.dump_file(self.root)).st_mode & 0o777
        self.assertEqual(mode, 0o644)

    def test_two_dumps_of_the_same_state_are_byte_for_byte_the_same(self):
        self.ingest("Eine Aussage, die zweimal gleich gedumpt wird.")
        first = self.dump_bytes()
        again = store_module.write_dump(self.root)
        self.assertFalse(again["changed"])
        self.assertEqual(first, self.dump_bytes())
        # And the dump the working set would produce is the file that is there.
        self.assertEqual(first, store_module.dump_of_working_set(self.root))

    def test_the_dump_changes_when_the_act_changed_something(self):
        self.ingest("Die erste Aussage dieses Laufs.", label="eins")
        before = self.dump_bytes()
        self.ingest(
            "Die zweite Aussage dieses Laufs.",
            doc="doc_register",
            quote=fixture_sets.QUOTE_REGISTER,
            label="zwei",
        )
        after = self.dump_bytes()
        self.assertNotEqual(before, after)
        self.assertIn("Die zweite Aussage dieses Laufs.", after.decode("utf-8"))

    def test_a_temporary_dump_file_is_never_left_behind(self):
        self.ingest("Eine Aussage, die keine Reste hinterlässt.")
        leftovers = [p.name for p in self.root.glob("aussagewerk.sql.*")]
        self.assertEqual(leftovers, [])

    def test_the_report_goes_to_stderr_so_a_json_run_stays_json(self):
        source = Path(self.where.name) / "json.jsonl"
        source.write_text(
            store_module.dump_jsonl(
                [
                    write_tests.ingestion_line(
                        "Eine Aussage für einen JSON-Lauf.",
                        "doc_one",
                        fixture_sets.QUOTE_ONE,
                        "Werk Neu",
                    )
                ]
            ),
            encoding="utf-8",
        )
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ingest_module.run(
                argparse.Namespace(
                    store=self.root, file=source, by="agent", label="json", write=True, json=True
                ),
                door=write_tests.VerifyingDoor(),
            )
        self.assertEqual(code, 0, err.getvalue())
        json.loads(out.getvalue())  # would raise if a backup line got into it
        self.assertIn("backup: dump", err.getvalue())


# --- the commit --------------------------------------------------------------


class DumpCommitTest(BackupTest):
    def test_one_act_is_one_commit_and_it_touches_only_the_dump(self):
        before = self.commits()
        self.ingest("Eine Aussage, die genau einen Commit kostet.")
        after = self.commits()
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual(self.files_of(after[0]), ["stores/aussagewerk.sql"])

    def test_every_act_adds_exactly_one_commit(self):
        before = len(self.commits())
        self.act("probe: der erste Akt")
        self.act("probe: der zweite Akt")
        self.act("probe: der dritte Akt")
        self.assertEqual(len(self.commits()), before + 3)
        for commit in self.commits()[:3]:
            self.assertEqual(self.files_of(commit), ["stores/aussagewerk.sql"])

    def test_a_backup_that_finds_the_dump_unchanged_commits_nothing(self):
        self.act("probe: einmal gesetzt")
        before = len(self.commits())
        err = io.StringIO()
        with redirect_stderr(err):
            report = store_module.after_act(self.root, "probe: noch einmal gesichert")
        self.assertFalse(report["dump"]["changed"])
        self.assertFalse(report["git"]["committed"])
        self.assertEqual(report["git"]["reason"], "unchanged since HEAD")
        self.assertEqual(len(self.commits()), before)
        self.assertIn("nothing committed (unchanged since HEAD)", err.getvalue())

    def test_the_commit_names_the_act_and_carries_no_trailer(self):
        self.ingest("Eine Aussage, deren Commit den Akt nennt.")
        message = git(self.repo, "log", "-1", "--format=%B")
        self.assertTrue(message.startswith("dump after act: ingest: 1 statements by agent"))
        self.assertNotIn("Co-Authored-By", message)
        self.assertEqual(
            git(self.repo, "log", "-1", "--format=%an <%ae>").strip(),
            "aussagewerk door <door@aussagewerk.local>",
        )
        # The committer is whoever runs the door; only the author is the door.
        self.assertEqual(
            git(self.repo, "log", "-1", "--format=%cn").strip(), "Testlauf"
        )

    def test_nothing_else_is_staged_or_swept_into_the_commit(self):
        (self.repo / "andere.txt").write_text("vom Eigentümer geändert\n", encoding="utf-8")
        git(self.repo, "add", "--", "andere.txt")
        (self.repo / "noch_eine.txt").write_text("nicht vorgemerkt\n", encoding="utf-8")

        self.ingest("Eine Aussage neben fremden Änderungen.")

        self.assertEqual(self.files_of(self.commits()[0]), ["stores/aussagewerk.sql"])
        # What Owner had staged is still staged, and what he had not is still not.
        self.assertEqual(
            git(self.repo, "diff", "--cached", "--name-only").split(), ["andere.txt"]
        )
        self.assertIn("?? noch_eine.txt", git(self.repo, "status", "--porcelain"))

    def test_a_store_outside_every_repository_is_a_note_and_no_error(self):
        outside = Path(self.where.name) / "draussen"
        shutil.copytree(self.master, outside)
        err = io.StringIO()
        with redirect_stderr(err):
            report = store_module.after_act(outside, "probe: ohne Repository")
        self.assertTrue(report["git"]["ok"])
        self.assertFalse(report["git"]["committed"])
        self.assertIsNone(report["git"]["repository"])
        self.assertIn("not inside a git repository", err.getvalue())

    def test_a_dump_git_ignores_is_said_and_not_committed(self):
        (self.repo / ".gitignore").write_text(
            "stores/db/\nstores/aussagewerk.sql\n", encoding="utf-8"
        )
        git(self.repo, "rm", "-q", "--cached", "stores/aussagewerk.sql")
        git(self.repo, "commit", "-qam", "den Dump ignorieren")
        before = len(self.commits())
        lines = self.act("probe: bei ignoriertem Dump")
        self.assertEqual(len(self.commits()), before)
        self.assertIn("is ignored by git", lines)


# --- the push ----------------------------------------------------------------


class PushTest(BackupTest):
    def test_without_a_remote_the_act_says_one_line_and_stands(self):
        lines = self.act("probe: ohne Remote")
        self.assertIn("no remote named 'backup'", lines)
        self.assertNotIn("WARNING", lines)
        self.assertEqual(store_module.dolt_head(self.root)["message"], "probe: ohne Remote")

    def test_init_names_a_remote_at_a_file_url_whose_path_has_a_space(self):
        where = self.remote_path()
        self.assertIn(" ", str(where))
        code, out, err = self.backup_command("--init", str(where))
        self.assertEqual(code, 0, out + err)
        remote = store_module.backup_remote(self.root)
        self.assertEqual(remote["name"], "backup")
        # Unencoded: Dolt takes the spaces as they are, in remote add, push and
        # clone alike, and `dolt remote -v` then shows a path Owner can paste.
        self.assertEqual(remote["url"], "file://" + str(where.resolve()))
        self.assertNotIn("%20", remote["url"])
        self.assertTrue(where.is_dir(), "--init creates the directory")
        self.assertIn("pushed", out + err)

    def test_a_clone_of_the_remote_holds_the_same_rows(self):
        self.backup_command("--init", str(self.remote_path()))
        self.ingest("Eine Aussage, die im Klon wieder auftauchen muss.")

        target = Path(self.where.name) / "klon"
        target.mkdir()
        done = subprocess.run(
            [store_module.DOLT, "clone", "file://" + str(self.remote_path().resolve()), "db"],
            cwd=str(target),
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr or done.stdout)
        self.assertEqual(self.counts(target), self.counts())
        self.assertEqual(
            store_module.dolt_head(target)["message"], store_module.dolt_head(self.root)["message"]
        )
        self.assertEqual(
            store_module.dolt_rows(
                target,
                "SELECT `text` FROM `statements` WHERE `text` LIKE '%im Klon%'",
                ("text",),
            ),
            [{"text": "Eine Aussage, die im Klon wieder auftauchen muss."}],
        )

    def test_a_push_that_cannot_reach_the_remote_is_a_warning_and_the_act_stands(self):
        self.backup_command("--init", str(self.remote_path()))
        shutil.rmtree(Path(self.where.name) / REMOTE_DIRECTORY)

        before = len(self.commits())
        err = io.StringIO()
        with redirect_stderr(err):
            head = store_module.dolt_act(
                self.root,
                "UPDATE `statements` SET `agent_note` = 'nach dem Verlust' WHERE `id` = 'K-1';",
                "probe: nach dem Verlust der Ablage",
            )
        self.assertEqual(head["message"], "probe: nach dem Verlust der Ablage")
        self.assertIn("WARNING push failed", err.getvalue())
        # The act stands: in the database, in the dump and in the repository.
        self.assertEqual(
            store_module.dolt_head(self.root)["message"], "probe: nach dem Verlust der Ablage"
        )
        self.assertIn("nach dem Verlust", self.dump_bytes().decode("utf-8"))
        self.assertEqual(len(self.commits()), before + 1)

    def test_init_refuses_to_point_an_existing_remote_somewhere_else(self):
        self.backup_command("--init", str(self.remote_path()))
        other = Path(self.where.name) / "andere Ablage"
        code, out, err = self.backup_command("--init", str(other))
        self.assertEqual(code, 1)
        self.assertIn("already has a remote named 'backup'", err)
        self.assertFalse(other.exists())
        self.assertEqual(
            store_module.backup_remote(self.root)["url"],
            "file://" + str(self.remote_path().resolve()),
        )

    def test_init_with_the_same_url_again_is_no_error(self):
        self.backup_command("--init", str(self.remote_path()))
        code, out, err = self.backup_command("--init", str(self.remote_path()))
        self.assertEqual(code, 0, out + err)
        self.assertIn("already there, at the same URL", out)


# --- the command -------------------------------------------------------------


class BackupCommandTest(BackupTest):
    def test_backup_on_request_dumps_commits_and_says_what_it_did(self):
        self.act("probe: ein Akt, dessen Dump schon liegt")
        code, out, err = self.backup_command()
        self.assertEqual(code, 0, out + err)
        self.assertIn("backup: dump aussagewerk.sql", out)
        self.assertIn("nothing committed (unchanged since HEAD)", out)
        self.assertIn("no remote named 'backup'", out)

    def test_status_says_the_dump_is_current_and_names_no_remote(self):
        self.act("probe: ein Akt vor dem Status")
        code, out, err = self.backup_command("--status")
        self.assertEqual(code, 0, out + err)
        self.assertIn("dump    aussagewerk.sql", out)
        self.assertIn("· current", out)
        self.assertIn("committed as it stands", out)
        self.assertIn("no remote named 'backup'", out)
        self.assertIn(store_module.dolt_head(self.root)["commit_hash"][:12], out)
        self.assertIn("probe: ein Akt vor dem Status", out)

    def test_status_writes_nothing(self):
        self.act("probe: ein Akt vor dem Status")
        before_files = sorted(p.name for p in self.root.iterdir())
        before_dump = self.dump_bytes()
        before_status = git(self.repo, "status", "--porcelain")
        before_log = self.rows("SELECT COUNT(*) AS `n` FROM `dolt_log`", ("n",))

        code, out, err = self.backup_command("--status")

        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before_files)
        self.assertEqual(self.dump_bytes(), before_dump)
        self.assertEqual(git(self.repo, "status", "--porcelain"), before_status)
        self.assertEqual(self.rows("SELECT COUNT(*) AS `n` FROM `dolt_log`", ("n",)), before_log)

    def test_status_says_when_there_is_no_dump_yet(self):
        store_module.dump_file(self.root).unlink()
        code, out, err = self.backup_command("--status")
        self.assertEqual(code, 0, out + err)
        self.assertIn("not there yet", out)

    def test_status_says_when_the_dump_no_longer_matches_the_store(self):
        store_module.dump_file(self.root).write_text("-- ein alter Dump\n", encoding="utf-8")
        code, out, err = self.backup_command("--status")
        self.assertEqual(code, 0, out + err)
        self.assertIn("STALE", out)
        self.assertIn("not committed yet", out)

    def test_status_names_the_remote_and_what_it_last_took(self):
        self.backup_command("--init", str(self.remote_path()))
        code, out, err = self.backup_command("--status")
        self.assertEqual(code, 0, out + err)
        self.assertIn("file://", out)
        self.assertIn(REMOTE_DIRECTORY, out)
        self.assertIn("the path is there", out)
        self.assertIn("the remote has the local head", out)

    def test_status_says_when_the_local_head_is_not_on_the_remote(self):
        self.backup_command("--init", str(self.remote_path()))
        shutil.rmtree(Path(self.where.name) / REMOTE_DIRECTORY)
        with redirect_stderr(io.StringIO()):
            self.act("probe: ein Akt, der die Ablage nicht erreicht")
        code, out, err = self.backup_command("--status")
        self.assertEqual(code, 0, out + err)
        self.assertIn("THE PATH IS NOT THERE", out)
        self.assertIn("the local head is NOT on the remote", out)

    def test_a_store_without_a_database_is_refused_with_a_reason(self):
        files_only = Path(self.where.name) / "nur_dateien"
        fixture_sets.build(files_only)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = cli.main(["--store", str(files_only), "backup", "--status"])
        self.assertEqual(code, 1)
        self.assertIn("no database at", err.getvalue())


if __name__ == "__main__":
    unittest.main()
