"""Door acts for mutable record notes and Owner's direct attestation."""

from __future__ import annotations

import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store  # noqa: E402
from door import belege_view, cli, statement, store  # noqa: E402


@unittest.skipUnless(shutil.which(store.DOLT) is not None, f"no dolt binary at {store.DOLT}")
class StatementMutationDoorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        master = fixture_store.build(Path(cls.tmp.name) / "master")
        ids = Path(cls.tmp.name) / "ids.txt"
        ids.write_text("S-1\nS-5\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli.main(
                ["--store", str(master), "import-files", "--ids-file", str(ids), "--write"]
            )
        assert code == 0
        cls.master = master

    def setUp(self):
        self.tmp_case = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_case.cleanup)
        self.root = Path(self.tmp_case.name) / "stores"
        shutil.copytree(self.master, self.root)

    def command(self, *words: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.root), "statement", *words])
        return code, out.getvalue() + err.getvalue()

    def loaded(self, statement_id: str):
        return store.load_store(self.root).by_id[statement_id]

    def test_record_note_dry_run_writes_nothing(self):
        before = self.loaded("S-1").record.get("note")
        code, output = self.command("note", "S-1", "--text", "Neue Notiz.", "--by", "mz")
        self.assertEqual(code, 0)
        self.assertIn("dry run", output)
        self.assertEqual(self.loaded("S-1").record.get("note"), before)

    def test_record_note_can_be_set_and_changed_without_changing_status(self):
        code, _ = self.command(
            "note", "S-1", "--text", "Erste neue Notiz.", "--by", "agent", "--write"
        )
        self.assertEqual(code, 0)
        code, _ = self.command(
            "note", "S-1", "--text", "Owners überarbeitete Notiz.", "--by", "mz", "--write"
        )
        self.assertEqual(code, 0)
        item = self.loaded("S-1")
        self.assertEqual(item.status, "attested")
        self.assertEqual(item.record["note"], "Owners überarbeitete Notiz.")
        history = store.dolt_rows(
            self.root,
            "SELECT `agent_note`, `message` FROM `dolt_history_statements` h "
            "JOIN `dolt_log` l ON l.`commit_hash` = h.`commit_hash` "
            "WHERE h.`id` = 'S-1' ORDER BY h.`commit_date`",
            ("agent_note", "message"),
        )
        values = [row["agent_note"] for row in history]
        self.assertIn("Erste neue Notiz.", values)
        self.assertIn("Owners überarbeitete Notiz.", values)

    def test_record_note_from_utf8_file_is_verbatim(self):
        path = Path(self.tmp_case.name) / "notiz.txt"
        text = "Erste Zeile.\n\nZweite Zeile mit ä und «Zitat».\n"
        path.write_text(text, encoding="utf-8")
        code, _ = self.command(
            "note", "S-5", "--file", str(path), "--by", "mz", "--write"
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.loaded("S-5").record["note"], text)

    def test_attestation_dry_run_writes_neither_status_nor_ruling(self):
        before = len(store.load_rulings(self.root))
        code, output = self.command("attest", "S-5", "--by", "mz")
        self.assertEqual(code, 0)
        self.assertIn("dry run", output)
        self.assertEqual(self.loaded("S-5").status, "proposed")
        self.assertEqual(len(store.load_rulings(self.root)), before)

    def test_mz_attestation_updates_status_and_appends_ruling_in_one_commit(self):
        before_log = len(store.dolt_rows(self.root, "SELECT `commit_hash` FROM `dolt_log`"))
        code, output = self.command(
            "attest", "S-5", "--by", "mz", "--note", "Direkt geprüft.", "--write"
        )
        self.assertEqual(code, 0)
        self.assertIn("proposed -> attested", output)
        self.assertEqual(self.loaded("S-5").status, "attested")
        rulings = [row for row in store.load_rulings(self.root) if row["id"] == "S-5"]
        direct = [row for row in rulings if row["_run"].startswith("door_")]
        self.assertEqual(len(direct), 1)
        self.assertEqual(direct[0]["response"], "ja")
        self.assertEqual(direct[0]["note"], "Direkt geprüft.")
        after_log = len(store.dolt_rows(self.root, "SELECT `commit_hash` FROM `dolt_log`"))
        self.assertEqual(after_log, before_log + 1)

    def test_direct_attestation_refuses_any_status_other_than_proposed(self):
        code, message = self.command("attest", "S-1", "--by", "mz")
        self.assertEqual(code, 1)
        self.assertIn("requires status 'proposed'", message)

    def test_mutations_refuse_a_missing_statement(self):
        code, message = self.command(
            "note", "S-missing", "--text", "Neue Notiz.", "--by", "mz"
        )
        self.assertEqual(code, 1)
        self.assertIn("no statement 'S-missing'", message)

    def test_note_change_does_not_rewrite_append_only_ruling_notes(self):
        before = store.load_rulings(self.root)
        code, _ = self.command(
            "note", "S-1", "--text", "Nur die Record-Notiz.", "--by", "mz", "--write"
        )
        self.assertEqual(code, 0)
        self.assertEqual(store.load_rulings(self.root), before)


class StatementMutationBackendTest(unittest.TestCase):
    def test_mutations_explicitly_refuse_the_file_backend(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = fixture_store.build(Path(temporary) / "files")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(
                    [
                        "--store",
                        str(root),
                        "statement",
                        "note",
                        "S-1",
                        "--text",
                        "Neue Notiz.",
                        "--by",
                        "mz",
                    ]
                )
            self.assertEqual(code, 1)
            self.assertIn("require the Dolt database", out.getvalue() + err.getvalue())


class FakeBelegwerk:
    """Answers read() and cite() the way the Belegwerk does, for one span."""

    def __init__(self, text, at, to, status, locator):
        self.text, self.at, self.to = text, at, to
        self.status, self.locator = status, locator
        self.calls = []

    def call(self, tool, **args):
        self.calls.append((tool, args))
        if tool == "read":
            return {
                "text": self.text,
                "selection_start_in_text": self.at,
                "selection_end_in_text": self.to,
            }
        start, end = self.locator
        return {
            "status": self.status,
            "locators": [{"text_start": start, "text_end": end, "exact": True}],
        }


class StatementBelegeReadTest(unittest.TestCase):
    """`statement belege`: the wording in bold, every Beleg under it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = fixture_store.build(Path(self.tmp.name) / "stores")

    def command(self, *words: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.root), "statement", "belege", *words])
        return code, out.getvalue() + err.getvalue()

    def test_wording_in_bold_then_its_beleg(self):
        code, output = self.command("S-1")
        self.assertEqual(code, 0)
        lines = output.splitlines()
        self.assertEqual(
            lines[0],
            "**S-1 (attested): Im erfundenen Modell gibt der Sicherheits-Sollwert das Ausmaß der "
            "benötigten Sicherheit vor.**",
        )
        self.assertIn("invented_measurement_2026 · printed pages 419, 420", lines[1])

    def test_several_ids_and_a_statement_without_beleg(self):
        code, output = self.command("S-1", "S-2")
        self.assertEqual(code, 0)
        self.assertIn("**S-1 (attested):", output)
        self.assertIn("**S-2 (parked):", output)
        self.assertIn("  no Beleg", output)

    def test_md_and_html_pages_are_written_into_out(self):
        out_dir = Path(self.tmp.name) / "pages"
        code, output = self.command(
            "S-1", "S-2", "--md", "--html", "--out", str(out_dir), "--context", "0"
        )
        self.assertEqual(code, 0)
        written = [Path(line) for line in output.splitlines()]
        self.assertEqual([p.suffix for p in written], [".md", ".html"])
        markdown = written[0].read_text(encoding="utf-8")
        self.assertIn("## S-1 · attested", markdown)
        self.assertIn("**Beleg 1** — invented_measurement_2026, S. 419–420", markdown)
        self.assertIn("*Kein eigener Beleg.*", markdown)
        page = written[1].read_text(encoding="utf-8")
        self.assertIn('<article id="S-1">', page)
        self.assertIn("Im erfundenen Modell gibt der Sicherheits-Sollwert das Ausmaß", page)

    def test_context_is_cut_around_the_span_and_checked_by_cite(self):
        text = "Satz davor. Die Belegstelle. Satz danach."
        door = FakeBelegwerk(text, at=12, to=28, status="verified", locator=(100, 116))
        beleg = {"doc_id": "doc", "text_start": 100, "text_end": 116, "quote": "Die Belegstelle."}
        context = belege_view.fetch_context(door, beleg, 3)
        self.assertEqual(
            (context["pre"], context["span"], context["post"]),
            ("Satz davor.", "Die Belegstelle.", "Satz danach."),
        )
        self.assertTrue(context["checked"])
        self.assertIn("context_sentences", door.calls[0][1])

    def test_context_says_so_when_cite_does_not_confirm(self):
        door = FakeBelegwerk("a b c", at=2, to=3, status="verified", locator=(5, 6))
        beleg = {"doc_id": "doc", "text_start": 100, "text_end": 101, "quote": "b"}
        context = belege_view.fetch_context(door, beleg, 3)
        self.assertFalse(context["checked"])
        self.assertIn("nicht", context["problem"])
        markdown = belege_view.markdown_check(context)
        self.assertIn("*Prüfung:* cite() bestätigt das Zitat an dieser Stelle nicht", markdown)

    def test_context_before_stands_above_the_quote_and_after_below(self):
        context = {"pre": "Davor.", "span": "Zitat.", "post": "Danach.", "checked": True, "problem": ""}
        node = {"id": "S-9", "status": "proposed", "text": "Eine Aussage.", "links": [],
                "belege": [{"work": "W", "printed_pages": ["1"], "quote": "Zitat.", "context": context}]}
        page = belege_view.render_html([node], datetime(2026, 9, 25))
        self.assertLess(page.index('class="context pre"'), page.index("<blockquote>"))
        self.assertLess(page.index("<blockquote>"), page.index('class="context post"'))
        markdown = belege_view.render_markdown([node], datetime(2026, 9, 25))
        self.assertLess(markdown.index("> > Davor."), markdown.index("> Zitat."))
        self.assertLess(markdown.index("> Zitat."), markdown.index("> > Danach."))

    def test_beleg_without_span_gets_no_context_but_a_reason(self):
        context = belege_view.fetch_context(None, {"source": "evidence/x.md"}, 3)
        self.assertNotIn("span", context)
        self.assertIn("kein Textbereich", context["problem"])

    def test_navigation_lists_all_and_steps_back_and_forth(self):
        page = (
            "<main><header><h1>T</h1></header>"
            '<article id="A">a</article><article class="draft" id="B">b</article>'
            '<article id="C">c</article></main>'
        )
        linked = belege_view.add_navigation(page)
        self.assertIn('<header id="top">', linked)
        self.assertIn('Alle Aussagen:</span> <a href="#A">A</a><a href="#B">B</a><a href="#C">C</a>', linked)
        middle = linked.split('id="B">', 1)[1].split("</div>", 1)[0]
        self.assertIn('<a href="#A">← A</a>', middle)
        self.assertIn('<a href="#top">↑ Anfang</a>', middle)
        self.assertIn('<a href="#C">C →</a>', middle)
        first = linked.split('id="A">', 1)[1].split("</div>", 1)[0]
        self.assertNotIn("←", first)

    def test_every_statement_gets_a_folded_note_and_the_page_a_copy_button(self):
        page = (
            '<main><header><h1>T</h1></header><article id="A"><p class="statement">a</p></article>'
            '<article class="draft" id="E1"><p class="statement">e</p><p>x</p></article></main>'
        )
        noted = belege_view.add_notes(page)
        self.assertEqual(noted.count('<details class="note-box">'), 2)
        self.assertIn('<p class="statement">a</p><details class="note-box">', noted)
        self.assertIn('data-id="E1"', noted)
        self.assertIn('id="copy-notes"', noted)
        self.assertLess(noted.index("<script>"), noted.index("</main>"))

    def test_an_unknown_id_is_reported_in_its_place_and_the_others_still_answer(self):
        # Changed 2026-09-25: an unknown id no longer refuses the whole call.
        code, output = self.command("S-999", "S-1")
        self.assertEqual(code, 0)
        lines = output.splitlines()
        self.assertEqual(lines[0], "**S-999: no statement with this id in this store**")
        self.assertEqual(lines[1], "")
        self.assertTrue(lines[2].startswith("**S-1 (attested): Im erfundenen Modell gibt der Sicherheits-Sollwert"))
        code, output = self.command("S-999")
        self.assertEqual((code, output), (0, "**S-999: no statement with this id in this store**\n"))

    def test_the_pages_leave_an_unknown_id_out_and_say_so_on_stderr(self):
        out_dir = Path(self.tmp.name) / "pages"

        def pages(*ids):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(
                    ["--store", str(self.root), "statement", "belege", *ids,
                     "--md", "--out", str(out_dir), "--context", "0"]
                )
            return code, out.getvalue(), err.getvalue()

        code, out, err = pages("S-1", "S-999")
        self.assertEqual(code, 0)
        written = [Path(line) for line in out.splitlines()]
        self.assertEqual([p.suffix for p in written], [".md"])
        markdown = written[0].read_text(encoding="utf-8")
        self.assertIn("## S-1 · attested", markdown)
        self.assertNotIn("S-999", markdown)
        self.assertEqual(
            err,
            "aussagewerk: S-999: no statement with this id in this store; not on the page\n",
        )
        code, out, err = pages("S-999")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("S-999: no statement with this id in this store", err)


if __name__ == "__main__":
    unittest.main()
