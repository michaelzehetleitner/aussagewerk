"""Statements with their Belege as a page to read: Markdown and HTML.

The view of ``statement belege --md / --html``.  It is a read (L4), built from
the same statement objects `statement show` serves: each statement's wording,
its status, then every Beleg with its work, printed pages and the quote in
full; a derived statement shows its derivation and its premises instead.
With a context of N sentences the page also shows, for each passage Beleg,
the N sentences before and after it, read from the Belegwerk at the moment the
page is written, and it checks the recorded quote with cite() on the recorded
offsets; the page says for each Beleg whether that check passed.  The context
is the Belegwerk's text, never the store's: the store holds only the quote.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from . import presenter

DERIVED_FROM = "derived_from"


def beleg_parts(beleg: dict) -> dict:
    """What a reader needs of one Beleg: where it stands, what it says, how to find it again.

    Work and printed page come from the record; where the record carries none,
    from what the Belegwerk said about this very passage when its context was
    read (attach_contexts: the printed page of cite()'s exact locator, the work
    from papers()).  "nicht erfasst" is said only when neither knows; a PDF
    position is never shown as a printed page.
    """
    context = beleg.get("context") or {}
    printed = [str(p) for p in (beleg.get("printed_pages") or []) if p is not None and str(p).strip()]
    if not printed:
        printed = [str(p) for p in (context.get("printed_pages") or []) if p is not None and str(p).strip()]
    if presenter.is_table_beleg(beleg):
        text = (
            f"Tabelle {beleg['table']}, Zeile {beleg.get('row')}, "
            f"Spalte {beleg.get('column')}: {beleg.get('value')}"
        )
    else:
        text = beleg.get("quote") or ""
    locator = ""
    if beleg.get("doc_id"):
        locator = f"doc {beleg['doc_id']}"
        if beleg.get("text_start") is not None:
            locator += f" · {beleg['text_start']}–{beleg['text_end']}"
    elif beleg.get("source"):
        locator = f"Quelle {beleg['source']}"
    return {
        "work": beleg.get("work") or beleg.get("source") or context.get("work")
        or "Werk nicht erfasst",
        "pages": "S. " + "–".join(printed[:1] + printed[-1:]) if len(printed) > 1
        else (f"S. {printed[0]}" if printed else "keine gedruckte Seite erfasst"),
        "text": text,
        "locator": locator,
        "note": beleg.get("note") or "",
        "context": beleg.get("context"),
    }


def context_label(context: dict) -> str:
    if context.get("checked"):
        return "Zitat an dieser Stelle von cite() bestätigt"
    return context.get("problem") or ""


def markdown_context(context: dict | None, side: str) -> list[str]:
    """The context before (`pre`) or after (`post`) the quote, as a nested block."""
    text = (context or {}).get(side) or ""
    if not text:
        return []
    label = "*Kontext davor*" if side == "pre" else "*Kontext danach*"
    return [label, "", f"> > {flowing(text)}", ""]


def markdown_check(context: dict | None) -> list[str]:
    return [f"*Prüfung:* {context_label(context)}", ""] if context else []


def html_context(context: dict | None, side: str) -> str:
    """The context before or after the quote as its own box, as running text."""
    text = (context or {}).get(side) or ""
    if not text:
        return ""
    body = html.escape(flowing(text))
    return f'<div class="context {side}">{body}</div>'


def html_check(context: dict | None) -> str:
    if not context:
        return ""
    mark = "ok" if context.get("checked") else "warn"
    return f'<div class="check {mark}">{html.escape(context_label(context))}</div>'


def open_belegwerk():
    """The Belegwerk's door on loopback, with the trace id its brief issues."""
    from belegwerk_client import Door  # imported here: only a context needs the server

    door = Door("aussagewerk-belege-view")
    answer = door.call("instructions")
    if isinstance(answer, dict) and answer.get("trace_id"):
        door.trace = answer["trace_id"]
    return door


def fetch_context(door, beleg: dict, sentences: int) -> dict:
    """The sentences around one passage Beleg, and whether cite() confirms its quote.

    Returns {"pre", "span", "post", "checked", "problem", "printed_pages"}; a
    Beleg without a document span (extraction era, table, text store) gets only
    the problem.  `printed_pages` are those cite() names for the passage's own
    exact locator, and only when it confirmed the quote there.
    """
    if presenter.is_table_beleg(beleg) or beleg.get("text_start") is None or not beleg.get("doc_id"):
        return {"problem": "kein Textbereich im Dokument erfasst, kein Kontext abrufbar"}
    doc, start, end = beleg["doc_id"], beleg["text_start"], beleg["text_end"]
    try:
        read = door.call(
            "read", doc_id=doc, start=start, end=end, context_sentences=sentences
        )
        text = read.get("text") or ""
        at, to = read.get("selection_start_in_text"), read.get("selection_end_in_text")
        if not isinstance(at, int) or not isinstance(to, int):
            return {"problem": "das Belegwerk liefert keinen Ausschnitt für diesen Bereich"}
        cite = door.call(
            "cite", doc_id=doc, quote=beleg.get("quote") or "",
            expected_start=start, expected_end=end,
        )
    except Exception as error:  # the page is still worth having without the context
        return {"problem": f"Belegwerk nicht erreichbar: {error}"}
    exact = [loc for loc in cite.get("locators") or [] if loc.get("exact")]
    checked = (
        cite.get("status") == "verified"
        and len(exact) == 1
        and (exact[0].get("text_start"), exact[0].get("text_end")) == (start, end)
    )
    return {
        "pre": text[:at].strip(),
        "span": text[at:to],
        "post": text[to:].strip(),
        "checked": checked,
        "problem": "" if checked else "cite() bestätigt das Zitat an dieser Stelle nicht",
        "printed_pages": [str(page) for page in exact[0].get("printed_pages") or [] if page is not None]
        if checked else [],
    }


def library_work(door, doc_id: str, cache: dict, domain: str = "research") -> str | None:
    """The work as the Belegwerk names the document (papers()), once per document."""
    from . import ingest  # the door's own form of a work: "<names> (<year>). <title>"

    paper = ingest.paper_of(door, getattr(door, "trace", None), doc_id, cache)
    return ingest.work_from_paper(paper, domain) if paper else None


def attach_contexts(nodes: list[dict], sentences: int, domain: str = "research") -> None:
    """Put a `context` on every Beleg of every node, from one Belegwerk session."""
    try:
        door = open_belegwerk()
    except Exception as error:
        door, failure = None, f"Belegwerk nicht erreichbar: {error}"
    papers: dict = {}
    for node in nodes:
        for beleg in node["belege"]:
            context = fetch_context(door, beleg, sentences) if door else {"problem": failure}
            if door and beleg.get("doc_id") and not (beleg.get("work") or beleg.get("source")):
                work = library_work(door, beleg["doc_id"], papers, domain)
                if work:
                    context["work"] = work
            beleg["context"] = context


def flowing(text: str) -> str:
    """Text as one running line: the PDF's line and page breaks (and blank lines
    between paragraphs) would otherwise tear a sentence apart on the page."""
    return re.sub(r"\s*\n\s*", " ", text).strip()


def premises_of(node: dict) -> list[dict]:
    return [
        link for link in node.get("links") or []
        if link.get("link_type") == DERIVED_FROM and link.get("direction") == "outgoing"
    ]


def render_markdown(nodes: list[dict], moment: datetime) -> str:
    ids = ", ".join(node["id"] for node in nodes)
    lines = [
        "# Aussagen mit Belegen",
        "",
        f"{ids} · erzeugt {moment:%Y-%m-%d %H:%M}",
        "",
    ]
    for node in nodes:
        lines += ["---", "", f"## {node['id']} · {node['status']}", "", f"**{node['text']}**", ""]
        if node["belege"]:
            for number, beleg in enumerate(node["belege"], 1):
                part = beleg_parts(beleg)
                lines.append(f"**Beleg {number}** — {part['work']}, {part['pages']}")
                lines.append("")
                lines += markdown_context(part["context"], "pre")
                if part["text"]:
                    lines.append(f"> {flowing(part['text'])}")
                else:
                    lines.append("> *kein Zitat hinterlegt*")
                lines.append("")
                lines += markdown_context(part["context"], "post")
                if part["note"]:
                    lines += [f"Notiz zum Beleg: {part['note']}", ""]
                if part["locator"]:
                    lines += [f"<sub>{part['locator']}</sub>", ""]
                lines += markdown_check(part["context"])
        else:
            lines += ["*Kein eigener Beleg.*", ""]
        premises = premises_of(node)
        if node.get("derivation") or premises:
            lines += ["**Abgeleitet aus**", ""]
            lines += [f"- {p['id']} ({p['status']}): {p['text']}" for p in premises]
            lines.append("")
            if node.get("derivation"):
                lines += [f"*Ableitung:* {node['derivation']}", ""]
    return "\n".join(lines)


STYLE = """
:root { --bg:#fbfaf7; --fg:#1d1d1b; --muted:#6b6962; --rule:#e4e1d8;
        --quote-bg:#f2efe6; --accent:#7a4b16; --context:#4f7196;
        --context-bg:#f3f5f7; --warn:#a33b2b; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#1b1b19; --fg:#e8e6df; --muted:#a19e95; --rule:#34332f;
          --quote-bg:#262521; --accent:#e0a867; --context:#7fa3c9;
          --context-bg:#20242a; --warn:#e58a78; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
       font: 17px/1.6 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; }
main { max-width: 46rem; margin: 0 auto; padding: 2rem 1rem 4rem; }
header h1 { font-size: 1.4rem; margin: 0 0 .25rem; }
header p { color: var(--muted); margin: 0; font-size: .9rem; }
nav { margin: 1rem 0 0; font-size: .9rem; }
nav a { color: var(--accent); margin-right: .75rem; text-decoration: none; }
.nav-label { color: var(--muted); margin-right: .5rem; }
html { scroll-behavior: smooth; }
.stepper { display: flex; justify-content: space-between; font-size: .8rem;
           margin-bottom: .6rem; }
.stepper a { color: var(--accent); text-decoration: none; }
.note-box { margin: -.5rem 0 1.25rem; font-size: .9rem; }
.note-box summary { cursor: pointer; color: var(--accent); }
.note-box textarea, #notes-fallback { width: 100%; margin-top: .4rem; padding: .5rem;
  font: inherit; color: var(--fg); background: var(--bg); border: 1px solid var(--rule);
  border-radius: 3px; }
.notes-bar { position: fixed; right: 1rem; bottom: 1rem; display: flex; gap: .6rem;
  align-items: center; font-size: .8rem; color: var(--muted); }
.notes-bar button { font: inherit; padding: .45rem .8rem; border-radius: 4px; cursor: pointer;
  border: 1px solid var(--accent); background: var(--bg); color: var(--accent); }
#notes-fallback { min-height: 10rem; font-family: ui-monospace, Menlo, monospace; }
article { border-top: 1px solid var(--rule); padding: 1.75rem 0 .5rem; }
.id { font-size: .85rem; color: var(--muted); letter-spacing: .02em; }
.status { display:inline-block; margin-left:.5rem; padding:0 .45rem; border-radius: 3px;
          border:1px solid var(--rule); font-size:.8rem; }
.statement { font-size: 1.2rem; font-weight: 650; line-height: 1.45; margin: .35rem 0 1.25rem; }
.beleg { margin: 0 0 1.25rem; }
details.beleg > summary, details.fold > summary { cursor: pointer; list-style: none; }
details.beleg > summary::before, details.fold > summary::before { content: "▾ "; color: var(--accent); }
details.beleg:not([open]) > summary::before, details.fold:not([open]) > summary::before { content: "▸ "; }
details.beleg:not([open]) { margin-bottom: .4rem; }
.source { font-size: .9rem; color: var(--muted); margin-bottom: .35rem; }
.source b { color: var(--fg); font-weight: 600; }
blockquote { margin: 0; padding: .75rem 1rem; background: var(--quote-bg);
             border-left: 3px solid var(--accent); border-radius: 2px;
             font-family: Georgia, "Iowan Old Style", serif; font-size: 1.05rem; }
.locator { font-size: .75rem; color: var(--muted); margin-top: .3rem;
           font-family: ui-monospace, Menlo, monospace; }
.none, .derivation { color: var(--muted); font-style: italic; }
.premises { margin: .25rem 0 1rem; padding-left: 1.2rem; }
.premises li { margin-bottom: .35rem; }
.context { padding: .6rem 1rem; border-left: 3px solid var(--context);
           background: var(--context-bg); border-radius: 2px; color: var(--muted);
           font-family: Georgia, "Iowan Old Style", serif; font-size: .95rem; }
.context.pre { margin-bottom: .35rem; }
.context.post { margin-top: .35rem; }
.check { font-size: .75rem; color: var(--muted); margin-top: .15rem; }
.check.warn { color: var(--warn); }
"""


def render_html(nodes: list[dict], moment: datetime, navigate: bool = True) -> str:
    esc = html.escape
    ids = ", ".join(node["id"] for node in nodes)
    out = [
        "<!doctype html>",
        '<html lang="de"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Belege {esc(ids)}</title><style>{STYLE}</style></head><body><main>",
        "<header><h1>Aussagen mit Belegen</h1>",
        f"<p>{esc(ids)} · erzeugt {moment:%Y-%m-%d %H:%M}</p>",
        "</header>",
    ]
    for node in nodes:
        out.append(f'<article id="{esc(node["id"])}">')
        out.append(
            f'<div class="id">{esc(node["id"])}<span class="status">{esc(node["status"])}</span></div>'
        )
        out.append(f'<p class="statement">{esc(node["text"])}</p>')
        if not node["belege"]:
            out.append('<p class="none">Kein eigener Beleg.</p>')
        for number, beleg in enumerate(node["belege"], 1):
            part = beleg_parts(beleg)
            out.append(f'<details class="beleg" open data-fold="{esc(node["id"])}:beleg{number}">')
            out.append(
                f'<summary class="source"><b>Beleg {number}</b> · {esc(part["work"])} · {esc(part["pages"])}</summary>'
            )
            quote = esc(flowing(part["text"])) if part["text"] else "<i>kein Zitat hinterlegt</i>"
            out.append(html_context(part["context"], "pre"))
            out.append(f"<blockquote>{quote}</blockquote>")
            out.append(html_context(part["context"], "post"))
            if part["note"]:
                out.append(f'<div class="source">Notiz zum Beleg: {esc(part["note"])}</div>')
            if part["locator"]:
                out.append(f'<div class="locator">{esc(part["locator"])}</div>')
            out.append(html_check(part["context"]))
            out.append("</details>")
        premises = premises_of(node)
        if node.get("derivation") or premises:
            out.append('<div class="source"><b>Abgeleitet aus</b></div><ul class="premises">')
            out += [
                f"<li><b>{esc(p['id'])}</b> ({esc(p['status'])}): {esc(p['text'])}</li>"
                for p in premises
            ]
            out.append("</ul>")
            if node.get("derivation"):
                out.append(f'<p class="derivation">Ableitung: {esc(node["derivation"])}</p>')
        out.append("</article>")
    out.append("</main></body></html>")
    page = "\n".join(out)
    return add_notes(add_navigation(page)) if navigate else page


ARTICLE = re.compile(r'<article([^>]*) id="([^"]+)">')


def add_navigation(page: str) -> str:
    """Links over a finished page: every statement listed under the header, and
    above each statement arrows to the one before and after and a way back up.

    Works on any page built of `<article id=…>` under one `<header>`, so a page
    that puts other articles beside the statements gets the same navigation.
    """
    ids = [match.group(2) for match in ARTICLE.finditer(page)]
    if not ids:
        return page
    nav = (
        '<nav><span class="nav-label">Alle Aussagen:</span> '
        + "".join(f'<a href="#{i}">{i}</a>' for i in ids)
        + "</nav>"
    )
    page = page.replace("<header>", '<header id="top">', 1)
    page = page.replace("</header>", nav + "</header>", 1)

    def stepper(match: re.Match) -> str:
        at = ids.index(match.group(2))
        back = f'<a href="#{ids[at - 1]}">← {ids[at - 1]}</a>' if at > 0 else "<span></span>"
        forth = f'<a href="#{ids[at + 1]}">{ids[at + 1]} →</a>' if at + 1 < len(ids) else "<span></span>"
        return (
            match.group(0)
            + f'<div class="stepper">{back}<a href="#top">↑ Anfang</a>{forth}</div>'
        )

    return ARTICLE.sub(stepper, page)


STATEMENT_OF_ARTICLE = re.compile(
    r'(<article[^>]* id="([^"]+)">.*?<p class="statement">.*?</p>)', re.DOTALL
)

NOTES_SCRIPT = """
<div class="notes-bar"><button type="button" id="copy-notes">Notizen als JSON kopieren</button>
<span id="copy-state"></span></div>
<textarea id="notes-fallback" readonly hidden></textarea>
<script>
(function () {
  var foldKey = "folds:" + location.pathname, folds = {};
  try { folds = JSON.parse(localStorage.getItem(foldKey) || "{}"); } catch (e) {}
  document.querySelectorAll("details[data-fold]").forEach(function (d) {
    var k = d.dataset.fold;
    if (k in folds) d.open = folds[k];
    d.addEventListener("toggle", function () {
      folds[k] = d.open;
      try { localStorage.setItem(foldKey, JSON.stringify(folds)); } catch (e) {}
    });
  });
  var key = "notes:" + location.pathname;
  var saved = {};
  try { saved = JSON.parse(localStorage.getItem(key) || "{}"); } catch (e) {}
  document.querySelectorAll("textarea.note").forEach(function (box) {
    var id = box.dataset.id;
    if (saved[id]) { box.value = saved[id]; box.closest("details").open = true; }
    box.addEventListener("input", function () {
      saved[id] = box.value;
      try { localStorage.setItem(key, JSON.stringify(saved)); } catch (e) {}
    });
  });
  function collect() {
    var notes = {};
    document.querySelectorAll("textarea.note").forEach(function (box) {
      if (box.value.trim()) notes[box.dataset.id] = box.value.trim();
    });
    return notes;
  }
  document.getElementById("copy-notes").addEventListener("click", function () {
    var data = collect();
    if (window.enrichNotes) data = window.enrichNotes(data);  // a page may add its own marks
    var text = JSON.stringify(data, null, 2);
    var state = document.getElementById("copy-state");
    function done(ok) {
      state.textContent = ok ? Object.keys(data).length + " Notiz(en) kopiert"
        : "Kopieren nicht erlaubt – JSON unten markiert, bitte mit Cmd+C kopieren";
    }
    function fallback() {
      var area = document.getElementById("notes-fallback");
      area.hidden = false; area.value = text; area.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) {}
      if (ok) area.hidden = true;
      done(ok);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
    } else { fallback(); }
  });
})();
</script>
"""


def add_notes(page: str) -> str:
    """A folded note field under each statement and one button that copies all
    notes as JSON, as sparse as matching allows: the notes by statement id.

    The notes live in the viewer's browser only (localStorage, per file); the
    store never sees them unless they are handed over.
    """
    def note_box(match: re.Match) -> str:
        sid = html.escape(match.group(2))
        return (
            match.group(1)
            + f'<details class="note-box"><summary>Notiz</summary>'
            f'<textarea class="note" data-id="{sid}" rows="4" '
            f'placeholder="Notiz zu {sid}"></textarea></details>'
        )

    page = STATEMENT_OF_ARTICLE.sub(note_box, page)
    return page.replace("</main>", NOTES_SCRIPT + "</main>", 1)


def file_stem(ids: list[str], moment: datetime) -> str:
    named = "_".join(ids[:3]) + (f"_und_{len(ids) - 3}_weitere" if len(ids) > 3 else "")
    return f"belege_{named}_{moment:%Y%m%d-%H%M%S}"


def write_pages(nodes: list[dict], directory: Path, markdown: bool, as_html: bool,
                context: int = 0, moment: datetime | None = None,
                domain: str = "research") -> list[Path]:
    """Write the requested pages into `directory`; return their paths.

    `context` > 0 fetches that many sentences around each passage Beleg.
    """
    moment = moment or datetime.now()
    if context > 0:
        attach_contexts(nodes, context, domain)
    directory.mkdir(parents=True, exist_ok=True)
    stem = file_stem([node["id"] for node in nodes], moment)
    written = []
    if markdown:
        path = directory / f"{stem}.md"
        path.write_text(render_markdown(nodes, moment), encoding="utf-8")
        written.append(path)
    if as_html:
        path = directory / f"{stem}.html"
        path.write_text(render_html(nodes, moment), encoding="utf-8")
        written.append(path)
    return written
