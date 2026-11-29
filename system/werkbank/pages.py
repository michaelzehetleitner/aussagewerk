"""The Werkbank's pages, as HTML strings: the overview, one list, the Kontrollblick.

Rendering only.  What a page shows is handed in by the server, read through
the door the moment the page is asked for; nothing here reads a file or the
store.  The look is the Belege page's (door/belege_view.py), so a Beleg reads
the same wherever Owner meets it.
"""

from __future__ import annotations

import html
import json
from urllib.parse import quote

from door import belege_view, lists, persons
from door.store import owner_token

esc = html.escape

STYLE_EXTRA = """
header a { color: var(--accent); }
nav { line-height: 1.9; }
header .where { font-family: ui-monospace, Menlo, monospace; font-size: .8rem; }
nav a.entered { color: var(--muted); text-decoration: line-through; }
nav a.marked::after { content: " •"; }
.mark { font-size: .85rem; color: var(--accent); margin-left: .8rem; cursor: pointer; }
input[type=checkbox] { accent-color: var(--accent); cursor: pointer; }
details.beleg > summary { display: flex; align-items: center; gap: .35rem; flex-wrap: wrap; }
.pdf { font-size: .8rem; color: var(--accent); margin-left: auto; text-decoration: none; }
.part-head { font-size: .85rem; font-weight: 600; color: var(--muted); margin: 1.1rem 0 .4rem;
  letter-spacing: .02em; }
.own-belege { margin: .4rem 0 0; }
.similar { margin: 1.4rem 0 1rem; padding: .5rem .8rem; border-left: 3px solid #3f8f6b;
  background: var(--context-bg); font-size: .9rem; }
.similar label { display: flex; gap: .45rem; align-items: baseline; margin: .25rem 0; }
.similar .head { font-size: .78rem; color: var(--muted); }
.choice-note { display: block; font-size: .78rem; color: var(--muted); margin-top: .15rem; }
.control-link { display: inline-block; border: 1px solid var(--accent); border-radius: 4px;
  padding: .35rem .7rem; color: var(--accent); text-decoration: none; margin: .7rem 0; }
.review-item { padding-top: 1rem; }
.review-item h2 { font-size: 1.1rem; }
.verbatim { white-space: pre-wrap; }
.review-evidence { margin: 0 0 1rem; }
.review-evidence .source { margin-top: .5rem; }
.assessment { color: var(--muted); font-size: .92rem; margin: .25rem 0 0; }
.entered-as { display: inline-block; margin-left: .8rem; font-size: .8rem; color: var(--muted); }
article.is-entered .statement { color: var(--muted); }
.saved { font-size: .75rem; color: var(--muted); margin-left: .6rem; }
.saved.error { color: var(--warn); }
.problems { color: var(--warn); font-size: .9rem; }
.howto { margin-top: 2.5rem; font-size: .9rem; color: var(--muted); }
.entry-flow { margin: 1rem 0; padding: .8rem 1rem; border-left: 3px solid var(--accent);
  background: var(--context-bg); font-size: .9rem; }
.entry-flow p { margin: .25rem 0; }
.howto h2 { font-size: 1rem; color: var(--fg); }
.howto summary { cursor: pointer; margin-top: 1rem; }
.howto code { display: block; margin: .3rem 0; font-size: .8rem; color: var(--fg);
  font-family: ui-monospace, Menlo, monospace; white-space: pre-wrap; }
textarea.sentence-edit { width: 100%; font: inherit; font-size: 1.1rem; font-weight: 600;
  line-height: 1.45; padding: .35rem .5rem; color: var(--fg); background: var(--bg);
  border: 1px solid var(--rule); border-radius: 3px; resize: none; overflow: hidden; }
.sentence-bar { display: flex; gap: .7rem; align-items: baseline; flex-wrap: wrap;
  font-size: .8rem; color: var(--muted); margin: .2rem 0 .6rem; }
.sentence-bar button, .eintragen button, .fassung-conflict button { font: inherit; font-size: .85rem;
  padding: .3rem .7rem; border-radius: 4px; cursor: pointer; border: 1px solid var(--accent);
  background: var(--bg); color: var(--accent); }
.sentence-bar button:disabled, .eintragen button:disabled { opacity: .45; cursor: not-allowed; }
.fassung-conflict { margin: .3rem 0 .8rem; padding: .5rem .8rem; border-left: 3px solid var(--warn);
  background: var(--context-bg); font-size: .9rem; }
details.fassungen { font-size: .85rem; margin: 0 0 .8rem; }
details.fassungen summary { cursor: pointer; color: var(--muted); }
.fassungen-list { margin: .3rem 0 0; padding-left: 1.2rem; }
.fassungen-list li { margin: .35rem 0; }
.fassung-head { display: block; font-size: .78rem; color: var(--muted); }
.lapsed { margin: .2rem 0 .6rem; }
.formulation { margin: 0 0 .9rem; }
.fassung-state { font-size: .8rem; color: var(--muted); margin: .1rem 0 .3rem; }
.formulation + .formulation { padding-top: .6rem; border-top: 1px dashed var(--rule); }
.formulation-head { display: flex; gap: .7rem; align-items: baseline; flex-wrap: wrap;
  font-size: .8rem; color: var(--muted); margin: 0 0 .25rem; }
.formulation-head .mark { margin-left: auto; }
.formulation-new { margin: 0 0 .9rem; padding-top: .6rem; border-top: 1px dashed var(--rule); }
/* Under the last sentence box: the "+" centred on its own line, below it
   "Fassungen speichern", left. */
.plus-row { text-align: center; margin: .1rem 0 .5rem; }
.formulation-head .detach { font: inherit; font-size: .78rem; padding: .1rem .5rem; cursor: pointer;
  border: 1px solid var(--rule); border-radius: 3px; background: transparent; color: var(--muted, inherit); }
.formulation-head .detach:hover { color: var(--accent); border-color: var(--accent); }
.formulation-head .detach:disabled { opacity: .45; cursor: not-allowed; }
article.is-detached { border-left: 3px solid var(--accent); padding-left: .8rem; }
.block-bar .save-fassungen { white-space: nowrap; }
/* On a wide window a block has two columns: the Belege, similar statements
   and note in the reading column, the sentence boxes in a floating box to the
   right, at the top of the window while Owner reads that block's Belege; the
   next block's box takes over where it begins.  Narrower, the boxes stand
   above the Belege, as they always did. */
@media (min-width: 1100px) {
  body.list-page main { max-width: 74rem; }
  body.list-page main > :not(article) { max-width: 46rem; }
  .block-grid { display: grid; grid-template-columns: minmax(0, 46rem) minmax(20rem, 26rem);
    column-gap: 1.5rem; align-items: start; }
  .block-grid > .reading { grid-column: 1; grid-row: 1; }
  .block-grid > .sentences { grid-column: 2; grid-row: 1; position: sticky; top: 1rem;
    max-height: calc(100vh - 2rem); overflow-y: auto; padding: .6rem .8rem;
    background: var(--context-bg); border: 1px solid var(--rule); border-radius: 4px; }
  .block-grid > .sentences textarea.sentence-edit { font-size: 1rem; }
}
.plus-row .add-formulation { font: inherit; font-size: 1.1rem; line-height: 1; width: 2rem; height: 2rem;
  border-radius: 50%; cursor: pointer; border: 1px solid var(--accent); background: var(--bg);
  color: var(--accent); }
.sentence-bar button.save-fassungen { font: inherit; font-size: .85rem; padding: .3rem .7rem;
  border-radius: 4px; cursor: pointer; border: 1px solid var(--accent); background: var(--bg);
  color: var(--accent); }
.sentence-bar button.save-fassungen:disabled { opacity: .45; cursor: not-allowed; }
.alt-band { margin: .2rem 0 .5rem; padding: .3rem .7rem; border-left: 3px solid var(--accent);
  background: var(--context-bg); font-size: .85rem; }
.alt-band a, .alt-names a { color: var(--accent); }
.alt-names { font-size: .82rem; color: var(--muted); margin: .1rem 0 .5rem; }
article.is-alternative { margin-left: 1.2rem; padding-left: .8rem; border-left: 2px dashed var(--rule); }
.eintragen { margin: 1rem 0; padding: .8rem 1rem; border-left: 3px solid var(--accent);
  background: var(--context-bg); font-size: .9rem; }
.eintragen button { font-weight: 600; margin-right: .6rem; }
#eintrag-ergebnis .done { border-left: 3px solid #3f8f6b; padding: .6rem .9rem; background: var(--context-bg); }
#eintrag-ergebnis .refused { border-left: 3px solid var(--warn); padding: .6rem .9rem; background: var(--context-bg); }
#eintrag-ergebnis a, .eintragen-hint a { color: var(--accent); }
table.lists { width: 100%; border-collapse: collapse; font-size: .95rem; margin-top: 1.5rem; }
table.lists td, table.lists th { text-align: left; padding: .4rem .3rem;
  border-bottom: 1px solid var(--rule); vertical-align: top; }
table.lists th { color: var(--muted); font-weight: 500; font-size: .8rem; }
table.lists a { color: var(--accent); text-decoration: none; }
"""

SCRIPT = """
<script>
(function () {
  var list = document.body.dataset.list;
  var saves = new Map(), failures = new Set(), dirtyNotes = new Set(), timers = new Map();
  function stateOf(article) {
    var pick = function (sel, key) {
      return Array.prototype.map.call(article.querySelectorAll(sel), function (box) {
        return key === "n" ? Number(box.dataset.n) : box.dataset.id; });
    };
    var note = article.querySelector("textarea.note").value;
    // A detached formulation stands alone: its own note, no marks at all.
    var detached = !!article.dataset && article.dataset.detached !== undefined;
    var belege = detached ? [] : pick("input[data-mark=beleg]:checked", "n");
    var similar = detached ? [] : pick("input[data-mark=similar]:checked", "id");
    // One answer per formulation of the block, the block's marks in each.
    return Array.prototype.map.call(article.querySelectorAll(".formulation"), function (f) {
      var tick = f.querySelector("input[data-mark=enter]");
      var answer = {
        label: f.dataset.label,
        enter: tick ? tick.checked : false,
        belege: belege,
        similar: similar,
        note: note.trim() ? note : null,
        wording: Number(f.dataset.wording) || 1
      };
      if (detached) answer.detached = true;
      return answer;
    });
  }
  function show(article, text, failed) {
    var where = article.querySelector(".saved");
    where.textContent = text;
    where.classList.toggle("error", !!failed);
  }
  function save(article) {
    clearTimeout(timers.get(article));
    dirtyNotes.delete(article);
    var state = stateOf(article);
    var work = (saves.get(article) || Promise.resolve()).then(function () {
      return fetch("/api/antwort/" + encodeURIComponent(list), {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Werkbank": "1"},
      body: JSON.stringify(state)
      });
    }).then(function (response) {
      return response.json().then(function (body) { return [response.ok, body]; });
    }).then(function (result) {
      if (!result[0]) { failures.add(article); show(article, "nicht gespeichert: " + result[1].error, true); return; }
      failures.delete(article);
      var at = new Date((Array.isArray(result[1]) ? result[1][0] : result[1]).at);
      show(article, "Bearbeitung gespeichert " + at.toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"}));
      var link = document.querySelector('nav a[href="#' + article.id + '"]');
      if (link) link.classList.toggle("marked", state.some(function (a) { return a.enter; }));
    }).catch(function (error) {
      failures.add(article); show(article, "nicht gespeichert: " + error, true);
    });
    saves.set(article, work);
    return work;
  }
  document.querySelectorAll("article[data-open]").forEach(function (article) {
    article.addEventListener("change", function (event) {
      if (event.target.matches("input[type=checkbox]")) save(article);
    });
    var note = article.querySelector("textarea.note");
    note.addEventListener("input", function () {
      dirtyNotes.add(article);
      clearTimeout(timers.get(article));
      timers.set(article, setTimeout(function () { save(article); }, 800));
    });
    note.addEventListener("blur", function () { if (dirtyNotes.has(article)) save(article); });
  });
  // The block script waits for pending saves before it makes an alternative.
  window.werkbankFlush = function () {
    dirtyNotes.forEach(function (article) { save(article); });
    return Promise.all(Array.from(saves.values())).then(function () { return failures.size === 0; });
  };
  document.querySelectorAll("a[data-review]").forEach(function (link) {
    link.addEventListener("click", function (event) {
      event.preventDefault();
      dirtyNotes.forEach(function (article) { save(article); });
      Promise.all(Array.from(saves.values())).then(function () {
        var status = document.querySelector(".review-save-status");
        if (failures.size) {
          status.textContent = "Die letzte Bearbeitung ist nicht gespeichert. Bitte prüfe die Fehlermeldung beim Entwurf.";
          return;
        }
        window.location.assign(link.href);
      });
    });
  });
  document.querySelectorAll("summary input").forEach(function (box) {
    box.addEventListener("click", function (event) { event.stopPropagation(); });
  });
})();
</script>
"""


BLOCK_SCRIPT = """
<script>
(function () {
  var list = document.body.dataset.list;
  var OWNER = document.body.dataset.owner;
  var BY = {agent: "vom Agenten"};
  BY[OWNER] = "von dir";
  var WHERE = {werkbank: "an der Werkbank", viewer: "im Beleg-Viewer",
               forschungsbank: "in der Forschungsbank", thread: "im Thread"};
  function describe(f) {
    var parts = ["Fassung " + f.wording, BY[f.by] || f.by];
    if (f.where) parts.push((WHERE[f.where] || f.where) + (f.where_detail ? " (" + f.where_detail + ")" : ""));
    else parts.push("aus der Liste");
    if (f.at) parts.push(f.at.replace("T", " ").replace("Z", " UTC"));
    return parts.join(" · ");
  }
  function node(tag, className, text) {
    var n = document.createElement(tag);
    if (className) n.className = className;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }
  var DETACH_TITLE = "Als eigene Aussage mit eigenen Belegen vorbereiten";
  function post(url, body) {
    return fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Werkbank": "1"},
      body: JSON.stringify(body)
    }).then(function (response) {
      return response.json().then(function (answer) { return [response.status, answer]; });
    });
  }
  // Every sentence box shows its whole text: it grows to its content on
  // load, while typing, after a save and for a new box; nothing scrolls inside.
  // Measuring shortens the box for a moment; a page or side box scrolled to
  // its end would then slide, so both are put back where they were.
  function fit(field) {
    if (!field || !field.style) return;
    var side = field.closest ? field.closest(".sentences") : null;
    var top = side ? side.scrollTop : 0, y = window.scrollY;
    field.style.height = "auto";
    field.style.height = (field.scrollHeight + 2) + "px";
    if (side && side.scrollTop !== top) side.scrollTop = top;
    if (window.scrollY !== y && window.scrollTo) window.scrollTo(window.scrollX, y);
  }
  function fitAll() {
    Array.prototype.forEach.call(document.querySelectorAll("textarea.sentence-edit"), fit);
  }
  window.addEventListener("resize", fitAll);
  document.querySelectorAll("article[data-open]").forEach(function (article) {
    var button = article.querySelector("button.save-fassungen");
    var plus = article.querySelector("button.add-formulation");
    var fresh = article.querySelector(".new-formulations");
    var blockState = article.querySelector(".block-state");
    if (!button) return;
    function boxes() { return Array.prototype.slice.call(article.querySelectorAll(".formulation")); }
    function newFields() { return fresh ? Array.prototype.slice.call(fresh.querySelectorAll("textarea")) : []; }
    var root = boxes()[0];
    function fieldOf(f) { return f.querySelector("textarea.sentence-edit"); }
    function changed(f) { return fieldOf(f).value.trim() !== fieldOf(f).dataset.saved; }
    function fresher(field) {
      var text = field.value.trim();
      return !!text && text !== fieldOf(root).dataset.saved && !field.dataset.done;
    }
    function sync() { button.disabled = !(boxes().some(changed) || newFields().some(fresher)); }
    boxes().forEach(function (f) {
      var field = fieldOf(f);
      field.addEventListener("input", function () { fit(field); sync(); });
      fit(field);
    });
    var shelf = article.querySelector(".formulations");
    var inPlaceFailed = false;
    // "loslösen" under an alternative: it leaves the block and its Belege and
    // waits, with a note of its own, for a draft of its own (lists.py).  The
    // page then loads again at that formulation, now standing by itself.
    function wireDetach(f) {
      var b = f.querySelector("button.detach");
      if (!b) return;
      b.addEventListener("click", function () {
        if (changed(f)) {
          blockState.textContent = "Erst „Fassungen speichern“: der Satz von " +
            f.dataset.label + " ist noch nicht gespeichert.";
          return;
        }
        if (!window.confirm("„" + f.dataset.label + "“ loslösen? Die Formulierung verlässt " +
            "diesen Vorschlag und seine Belege. Sie wartet dann mit einer eigenen Notiz darauf, " +
            "dass ein Agent auf deinen Auftrag einen eigenen Entwurf mit den passenden Belegen " +
            "daraus macht.")) return;
        b.disabled = true;
        var flushed = window.werkbankFlush ? window.werkbankFlush() : Promise.resolve(true);
        flushed.then(function (saved) {
          if (!saved) {
            blockState.textContent = "Erst die letzte Bearbeitung speichern: sie ist nicht gespeichert.";
            b.disabled = false;
            return;
          }
          return post("/api/antwort/" + encodeURIComponent(list), {
            label: f.dataset.label, enter: false, belege: [], similar: [], note: null,
            wording: Number(f.dataset.wording) || 1, detached: true
          }).then(function (answer) {
            if (answer[0] === 200) {
              // A new address, so the page loads afresh and opens at the
              // formulation, now standing by itself; the list ignores the query.
              window.location.assign(window.location.pathname + "?losgeloest=" +
                encodeURIComponent(f.dataset.label) + "#" + encodeURIComponent(f.dataset.label));
              return;
            }
            blockState.textContent = "Nicht losgelöst: " + (answer[1].error || answer[0]);
            b.disabled = false;
          });
        }).catch(function (error) {
          blockState.textContent = "Nicht losgelöst: " + error;
          b.disabled = false;
        });
      });
    }
    boxes().forEach(wireDetach);
    // A new box has the lines of a saved alternative from the start (label,
    // "Alternative, von dir ...", vormerken, Fassung line), holding stand-ins,
    // so its text field does not move when it is saved.  The cursor goes
    // into it, at the end of the text.
    if (plus) plus.addEventListener("click", function () {
      var box = node("div", "formulation-new");
      var head = node("div", "formulation-head");
      head.appendChild(node("span", "f-label", "neue Formulierung"));
      head.appendChild(node("span", "alt-when",
        "Alternative, von dir an der Werkbank, wird beim Speichern angelegt"));
      var mark = node("label", "mark");
      mark.title = "Erst nach dem Speichern";
      var tick = node("input");
      tick.type = "checkbox";
      tick.disabled = true;
      mark.appendChild(tick);
      mark.appendChild(node("span", null, " vormerken"));
      head.appendChild(mark);
      box.appendChild(head);
      var field = node("textarea", "statement sentence-edit");
      field.rows = 1;
      field.value = fieldOf(root).dataset.saved;
      field.addEventListener("input", function () { fit(field); sync(); });
      box.appendChild(field);
      box.appendChild(node("div", "alt-state", "Fassung 1 · noch nicht gespeichert"));
      fresh.appendChild(box);
      fit(field);
      sync();
      field.focus({preventScroll: true});
      field.setSelectionRange(field.value.length, field.value.length);
    });
    function saveBox(f) {
      var field = fieldOf(f), state = f.querySelector(".fassung-state");
      var conflict = f.querySelector(".fassung-conflict");
      var basis = Number(f.dataset.basis || f.dataset.wording) || 1;
      return post("/api/fassung/" + encodeURIComponent(list), {
        label: f.dataset.label, based_on: basis, text: field.value.trim(),
        text_lang: f.dataset.lang || "de"
      }).then(function (answer) {
        var status = answer[0], body = answer[1];
        if (status === 200 && body.state === "written") {
          var fold = f.querySelector("details.fassungen");
          if (fold && body.previous) {
            fold.hidden = false;
            var li = node("li");
            li.appendChild(node("span", "fassung-head", describe(body.previous)));
            li.appendChild(node("span", "fassung-text", body.previous.text));
            fold.querySelector("ol").appendChild(li);
            fold.querySelector("summary").textContent =
              "Frühere Fassungen (" + fold.querySelectorAll("li").length + ")";
          }
          f.dataset.wording = String(body.current.wording);
          delete f.dataset.basis;
          field.dataset.saved = body.current.text;
          fit(field);
          conflict.hidden = true;
          state.textContent = describe(body.current) + " · gespeichert";
          return;
        }
        if (status === 200) { state.textContent = "Unverändert: der Satz gleicht der aktuellen Fassung."; return; }
        if (status === 409 && body.state === "conflict" && body.current) {
          conflict.textContent = "";
          conflict.appendChild(node("div", null,
            "Inzwischen gibt es eine neuere Fassung, " + describe(body.current) + ":"));
          conflict.appendChild(node("div", "fassung-text", body.current.text));
          conflict.appendChild(node("div", null, "Nichts gespeichert. Dein Text steht noch im Feld."));
          var take = node("button", null, "Auf Fassung " + body.current.wording + " aufbauen");
          take.type = "button";
          take.addEventListener("click", function () {
            f.dataset.basis = String(body.current.wording);
            f.dataset.wording = String(body.current.wording);
            field.dataset.saved = body.current.text;
            conflict.hidden = true;
            state.textContent = "Grundlage jetzt Fassung " + body.current.wording + "; speichere erneut.";
            sync();
          });
          conflict.appendChild(take);
          conflict.hidden = false;
          return;
        }
        state.textContent = "Nicht gespeichert: " + ((body.problems || []).join("; ") || body.error || status);
      });
    }
    // A new box that made an alternative becomes that alternative's box where
    // it stands: its label, its Fassung line, its own vormerken.  The page is
    // not loaded again, so nothing moves.  An unexpected answer throws, and
    // the page then offers a reload instead of doing one.
    function becomeFormulation(field, body) {
      var record = body.record, made = record && record.alternative_of;
      if (!body.label || !record || !made) throw new Error("unerwartete Antwort");
      var box = field.parentNode;
      // From the new boxes' place to the end of the formulations: the same
      // spot.  Moved first and named after, so it never stands for a moment
      // without its separator line and nothing slides.
      shelf.appendChild(box);
      box.className = "formulation";
      box.id = body.label;
      box.dataset.label = body.label;
      box.dataset.wording = "1";
      box.dataset.lang = record.text_lang || root.dataset.lang || "de";
      // The stand-ins give way to the real label and time; the head keeps at
      // least its height, so the text field below it stays where it is.
      var head = box.querySelector(".formulation-head");
      var tall = head.offsetHeight;
      head.querySelector(".f-label").textContent = body.label;
      head.querySelector(".alt-when").textContent = "Alternative, von dir an der Werkbank, " +
        (made.at || "").replace("T", " ").replace("Z", " UTC");
      head.querySelector(".mark").removeAttribute("title");
      var tick = head.querySelector("input");
      tick.disabled = false;
      tick.dataset.mark = "enter";
      var detach = node("button", "detach", "loslösen");
      detach.type = "button";
      detach.title = DETACH_TITLE;
      head.appendChild(detach);
      if (tall && head.offsetHeight < tall) head.style.minHeight = tall + "px";
      field.dataset.saved = record.text;
      field.value = record.text;
      delete field.dataset.done;
      var line = box.querySelector(".alt-state");
      line.className = "fassung-state";
      line.textContent = describe({wording: 1, by: OWNER, where: "werkbank", at: made.at}) + " · angelegt";
      var conflict = node("div", "fassung-conflict");
      conflict.hidden = true;
      box.appendChild(conflict);
      var fold = node("details", "fassungen");
      fold.hidden = true;
      fold.appendChild(node("summary", null, "Frühere Fassungen (0)"));
      fold.appendChild(node("ol", "fassungen-list"));
      box.appendChild(fold);
      fit(field);
      wireDetach(box);
      var count = boxes().length;
      var tally = article.querySelector(".f-count");
      if (tally) { tally.textContent = count + " Formulierungen"; tally.hidden = count < 2; }
      var link = document.querySelector('nav a[href="#' + article.id + '"]');
      if (link) link.textContent = article.id + (count > 1 ? " +" + (count - 1) : "");
    }
    function saveNew(field) {
      var state = field.parentNode.querySelector(".alt-state");
      var basis = Number(root.dataset.altbasis || root.dataset.wording) || 1;
      return post("/api/alternative/" + encodeURIComponent(list), {
        of: root.dataset.label, based_on: basis, text: field.value.trim(),
        text_lang: root.dataset.lang || "de"
      }).then(function (answer) {
        var status = answer[0], body = answer[1];
        if (status === 200 && body.state === "written") {
          field.dataset.done = "1";
          try {
            becomeFormulation(field, body);
          } catch (error) {
            state.textContent = "Angelegt als " + (body.label || "?") + ".";
            inPlaceFailed = true;
          }
          return body.label;
        }
        if (status === 409 && body.state === "conflict" && body.current) {
          root.dataset.altbasis = String(body.current.wording);
          state.textContent = "Inzwischen gibt es Fassung " + body.current.wording + ": „" +
            body.current.text + "“. Nichts angelegt; dein Text steht noch im Feld. " +
            "Speichere erneut, um die Alternative zu dieser Fassung anzulegen.";
          return null;
        }
        state.textContent = "Nicht angelegt: " + ((body.problems || []).join("; ") || body.error || status);
        return null;
      });
    }
    button.addEventListener("click", function () {
      if (button.disabled) return;
      button.disabled = true;
      // The line with the button and its message keeps at least the room it
      // had: were it to shrink, a side box scrolled to its end would slide up.
      var bar = button.parentNode;
      if (bar && bar.offsetHeight) {
        bar.style.minHeight = Math.max(bar.offsetHeight, parseFloat(bar.style.minHeight) || 0) + "px";
      }
      blockState.textContent = "Wird gespeichert …";
      var created = [], unsaved = false;
      inPlaceFailed = false;
      var chain = Promise.resolve();
      boxes().filter(changed).forEach(function (f) { chain = chain.then(function () { return saveBox(f); }); });
      var pending = newFields().filter(fresher);
      if (pending.length) {
        chain = chain.then(function () {
          return window.werkbankFlush ? window.werkbankFlush() : true;
        }).then(function (saved) {
          if (!saved) {
            unsaved = true;
            return;
          }
          var inner = Promise.resolve();
          pending.forEach(function (field) {
            inner = inner.then(function () { return saveNew(field); })
              .then(function (label) { if (label) created.push(label); });
          });
          return inner;
        });
      }
      chain.then(function () {
        blockState.textContent = unsaved
          ? "Erst die letzte Bearbeitung speichern: sie ist nicht gespeichert."
          : created.length ? "Angelegt: " + created.join(", ") + "." : "";
        if (inPlaceFailed) {
          blockState.textContent = "Gespeichert; die Seite konnte das nicht an Ort und Stelle zeigen. ";
          var again = node("a", null, "Seite neu laden");
          again.href = window.location.pathname + window.location.search;
          blockState.appendChild(again);
        }
        sync();
      }).catch(function (error) {
        blockState.textContent = "Nicht gespeichert: " + error;
        sync();
      });
    });
  });
  // The boxes have grown to their text by now; only now does an address with
  // a formulation (after "loslösen", say) land where that formulation stands.
  var wanted = window.location && window.location.hash;
  if (wanted && wanted.length > 1) {
    var target = document.getElementById(decodeURIComponent(wanted.slice(1)));
    if (target && target.scrollIntoView) target.scrollIntoView();
  }
})();
</script>
"""


REVIEW_SCRIPT = """
<script>
(function () {
  var box = document.querySelector(".eintragen");
  if (!box) return;
  var button = box.querySelector("button");
  var where = document.getElementById("eintrag-ergebnis");
  var sitzung = (window.crypto && window.crypto.randomUUID) ? window.crypto.randomUUID()
    : Array.prototype.map.call(window.crypto.getRandomValues(new Uint8Array(16)),
        function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  function node(tag, className, text) {
    var n = document.createElement(tag);
    if (className) n.className = className;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }
  function reloadLink() {
    var a = node("a", null, "Kontrollblick neu laden");
    a.href = window.location.pathname + window.location.search;
    return a;
  }
  button.addEventListener("click", function () {
    if (button.disabled) return;
    button.disabled = true;
    where.textContent = "";
    where.appendChild(node("p", null, "Wird eingetragen …"));
    fetch("/api/eintragen/" + encodeURIComponent(box.dataset.list), {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Werkbank": "1"},
      body: JSON.stringify({stand: JSON.parse(box.dataset.stand),
                            auswahl: JSON.parse(box.dataset.auswahl), sitzung: sitzung})
    }).then(function (response) {
      return response.json().then(function (body) { return [response.ok, body]; });
    }).then(function (answer) {
      var ok = answer[0], body = answer[1];
      where.textContent = "";
      if (ok) {
        var done = node("div", "done");
        done.appendChild(node("p", null, body.wiederholt
          ? "Schon eingetragen (zweiter Klick, nichts erneut eingetragen):"
          : "Eingetragen, als deine Aussagen:"));
        var ul = node("ul");
        body.eingetragen.forEach(function (item) {
          var s = item.statement || {};
          var li = node("li");
          li.appendChild(node("b", null, item.id + " · " + (s.status || "") + " · " + item.label +
            " (Fassung " + item.wording + ")"));
          li.appendChild(node("div", "verbatim", s.text || ""));
          (s.belege || []).forEach(function (b) {
            li.appendChild(node("div", "source", (b.work || "") + " · S. " + (b.printed_pages || []).join(", ")));
          });
          ul.appendChild(li);
        });
        done.appendChild(ul);
        if (body.commit) done.appendChild(node("p", null, "Dolt-Commit " + body.commit));
        var back = node("a", null, body.liste_verschoben ? "Alle Listen" : "Zur Liste");
        back.href = body.liste_verschoben ? "/" : "/liste/" + encodeURIComponent(body.liste);
        done.appendChild(back);
        where.appendChild(done);
        return;
      }
      var refused = node("div", "refused");
      refused.appendChild(node("p", null, body.error || "Nicht eingetragen."));
      (body.problems || []).forEach(function (p) { refused.appendChild(node("div", null, p)); });
      refused.appendChild(reloadLink());
      where.appendChild(refused);
    }).catch(function (error) {
      where.textContent = "";
      var refused = node("div", "refused", "Keine Antwort der Werkbank: " + error + ". Prüfe die Liste, bevor du es erneut versuchst. ");
      refused.appendChild(reloadLink());
      where.appendChild(refused);
    });
  });
})();
</script>
"""


def page(title: str, body: str, list_name: str | None = None, scripts: str = "") -> str:
    data = (
        f' class="list-page" data-list="{esc(list_name)}" data-owner="{esc(owner_token())}"'
        if list_name else ""
    )
    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="de"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f"<title>{esc(title)}</title>",
            f"<style>{belege_view.STYLE}{STYLE_EXTRA}</style></head>",
            f"<body{data}><main>",
            body,
            "</main>",
            (SCRIPT + BLOCK_SCRIPT) if list_name else "",
            scripts,
            "</body></html>",
        ]
    )


# --- the overview -----------------------------------------------------------


def render_overview(rows: list, others: int, store_label: str) -> str:
    """The lists in the waiting room, one row each."""
    out = [
        "<header><h1>Werkbank</h1>",
        f'<p>Die Listen im Warteraum · <span class="where">{esc(store_label)}</span></p>',
        "</header>",
    ]
    if not rows:
        out.append('<p class="none">Keine Liste im Warteraum.</p>')
    else:
        out.append('<table class="lists"><tr><th>Liste</th><th>offen</th>'
                   "<th>eingetragen</th><th>vorgemerkt</th></tr>")
        for row in rows:
            out.append(
                f'<tr><td><a href="/liste/{quote(row["name"])}">{esc(row["title"] or row["name"])}</a>'
                f'<br><span class="locator">{esc(row["name"])}</span></td>'
                f'<td>{row["drafts"]}</td><td>{row["entered"]}</td><td>{row["marked"]}</td></tr>'
            )
        out.append("</table>")
    if others:
        out.append(
            f'<p class="howto">Außerdem {others} andere Dateien im Warteraum, die keine Liste '
            "sind (nicht jeder Entwurf hat einen Kurznamen).</p>"
        )
    return page("Werkbank", "\n".join(out))


# --- one list ---------------------------------------------------------------


def viewer_link(viewer: str, beleg: dict) -> str | None:
    """Into the Beleg viewer at this passage, by the viewer's hand-over link form."""
    if not viewer or not beleg.get("doc_id") or beleg.get("text_start") is None:
        return None
    return (
        f"{viewer.rstrip('/')}/viewer/{quote(beleg['doc_id'])}"
        f"#stelle={beleg['text_start']}:{beleg['text_end']}"
    )


def statement_state(node: dict) -> str:
    """A stored statement's status, and in a store with a list of persons its author."""
    author = persons.by_words((node.get("author") or "").removesuffix("+llm"))
    return f"{node['status']}, {author}" if author else node["status"]


def render_similar(label: str, record: dict, answer: dict, statements: dict, locked: str) -> list:
    items = lists.read_statement_choices(record)
    if not items:
        return []
    chosen = set(answer.get("similar") or [])
    out = [
        '<div class="similar"><h3 class="part-head">Aussagen im Aussagewerk, die als weiterer '
        "Beleg mitkommen können</h3>"
        '<div class="head">Eigene Aussagen mit eigenen Belegen; anhaken, was mitkommt.</div>'
    ]
    for item in items:
        sid = item.get("id")
        node = statements.get(sid)
        mark = lists.SIMILAR_MARKS.get(item.get("mark"), "")
        text = (
            f"({esc(statement_state(node))}) {esc(node['text'])}" if node else "<i>nicht im Aussagewerk</i>"
        )
        note = (
            f'<span class="choice-note">Hinweis aus der Vorschlagsliste: {esc(item["note"])}</span>'
            if item.get("note") else ""
        )
        checked = " checked" if sid in chosen else ""
        disabled = locked or ("" if node else " disabled")
        out.append(
            f'<label><input type="checkbox" data-mark="similar" data-id="{esc(sid)}"{checked}{disabled}>'
            f"<span><b>{mark} {esc(sid)}</b> {text}{note}</span></label>"
        )
    out.append("</div>")
    return out


def render_beleg(number: int, beleg: dict, chosen: set, locked: str, viewer: str,
                 anchor: str | None = None) -> list:
    part = belege_view.beleg_parts(beleg)
    link = viewer_link(viewer, beleg)
    checked = " checked" if number in chosen else ""
    ident = f' id="{esc(anchor)}"' if anchor else ""
    out = [
        f'<details class="beleg"{ident} open>',
        f'<summary class="source"><input type="checkbox" data-mark="beleg" data-n="{number}"'
        f' title="als Beleg mitnehmen"{checked}{locked}>'
        f'<b>Beleg {number}</b> · {esc(part["work"])} · {esc(part["pages"])}'
        + (f'<a class="pdf" href="{esc(link)}" target="_blank" rel="noopener">im PDF ansehen ↗</a>' if link else "")
        + "</summary>",
        belege_view.html_context(part["context"], "pre"),
        f'<blockquote>{esc(belege_view.flowing(part["text"])) if part["text"] else "<i>kein Zitat</i>"}</blockquote>',
        belege_view.html_context(part["context"], "post"),
    ]
    if part["locator"]:
        out.append(f'<div class="locator">{esc(part["locator"])}</div>')
    out.append(belege_view.html_check(part["context"]))
    out.append("</details>")
    return out


def stepper(before: str | None, after: str | None) -> str:
    back = f'<a href="#{esc(before)}">← {esc(before)}</a>' if before else "<span></span>"
    forth = f'<a href="#{esc(after)}">{esc(after)} →</a>' if after else "<span></span>"
    return f'<div class="stepper">{back}<a href="#top">↑ Anfang</a>{forth}</div>'


WHERE_WORDS = {
    "werkbank": "an der Werkbank", "viewer": "im Beleg-Viewer",
    "forschungsbank": "in der Forschungsbank", "thread": "im Thread",
}


def describe_fassung(fassung: dict) -> str:
    """Fassung n · who · where · when, as the fold and the save line say it."""
    by_words = {token: persons.by_words(token) for token in persons.names() or ()}
    by_words.update({owner_token(): "von dir", "agent": "vom Agenten"})
    parts = [f"Fassung {fassung['wording']}", by_words.get(fassung["by"], fassung["by"])]
    if fassung.get("where"):
        detail = f" ({fassung['where_detail']})" if fassung.get("where_detail") else ""
        parts.append(WHERE_WORDS.get(fassung["where"], fassung["where"]) + detail)
    else:
        parts.append("aus der Liste")
    if fassung.get("at"):
        parts.append(fassung["at"].replace("T", " ").replace("Z", " UTC"))
    return " · ".join(parts)


def render_sentence(fassungen: list, open_draft: bool) -> list:
    """The current Fassung, editable in place on an open draft, the earlier ones folded."""
    latest = fassungen[-1]
    if open_draft:
        out = [
            '<div class="sentence">',
            f'<textarea class="statement sentence-edit" rows="2" aria-label="Satz, aktuelle Fassung"'
            f' data-saved="{esc(latest["text"] or "")}">{esc(latest["text"] or "")}</textarea>',
            '<div class="sentence-bar"><button type="button" class="save-fassung" disabled>'
            "Fassung speichern</button>"
            f'<span class="fassung-state">{esc(describe_fassung(latest))}</span></div>',
            '<div class="fassung-conflict" role="status" hidden></div>',
            "</div>",
        ]
    else:
        out = [f'<p class="statement">{esc(latest["text"] or "")}</p>']
    earlier = fassungen[:-1]
    if earlier or open_draft:
        out.append(
            f'<details class="fassungen"{"" if earlier else " hidden"}>'
            f"<summary>Frühere Fassungen ({len(earlier)})</summary>"
            '<ol class="fassungen-list">'
            + "".join(
                f'<li><span class="fassung-head">{esc(describe_fassung(f))}</span>'
                f'<span class="fassung-text">{esc(f["text"] or "")}</span></li>'
                for f in earlier
            )
            + "</ol></details>"
        )
    return out


def render_draft(
    record: dict, answer: dict, entered_as: str | None, statements: dict, viewer: str,
    before: str | None = None, after: str | None = None,
    inactive_reason: str | None = None,
    fassungen: list | None = None,
    lapsed: bool = False,
    alternatives: list | None = None,
) -> list:
    from door.waiting_wordings import history

    label = record["label"]
    made_from = record.get("alternative_of") if isinstance(record.get("alternative_of"), dict) else None
    fassungen = fassungen or history(record, None)
    latest = fassungen[-1]
    locked = " disabled" if entered_as or inactive_reason else ""
    enter = " checked" if answer.get("enter") and not lapsed else ""
    proposed = lists.proposed_words().get(record.get("proposed"), record.get("proposed") or "")
    css = (["is-entered"] if entered_as else []) + (["is-alternative"] if made_from else [])
    classes = f' class="{" ".join(css)}"' if css else ""
    open_draft = not (entered_as or inactive_reason)
    open_mark = " data-open" if open_draft else ""
    data = f' data-wording="{latest["wording"]}" data-lang="{esc(latest["text_lang"] or "de")}"'
    out = [f'<article{classes}{open_mark}{data} id="{esc(label)}">', stepper(before, after)]
    out.append(
        f'<div class="id">{esc(label)}'
        + (f'<span class="status">{esc(proposed)}</span>' if proposed else "")
        + (
            f'<span class="entered-as">eingetragen als {esc(entered_as)}</span>'
            if entered_as
            else f'<span class="entered-as">{esc(inactive_reason)}</span>'
            if inactive_reason
            else f'<label class="mark"><input type="checkbox" data-mark="enter"{enter}> zur Übernahme vormerken</label>'
        )
        + '<span class="saved"></span></div>'
    )
    if made_from:
        when = (made_from.get("at") or "").replace("T", " ").replace("Z", " UTC")
        out.append(
            f'<p class="alt-band">Alternative zu <a href="#{esc(made_from["label"])}">'
            f'{esc(made_from["label"])}</a> (zu Fassung {made_from["wording"]}), von dir an der '
            f"Werkbank, {esc(when)}</p>"
        )
    if alternatives:
        out.append(
            '<p class="alt-names">Alternativen: '
            + ", ".join(f'<a href="#{esc(a)}">{esc(a)}</a>' for a in alternatives)
            + "</p>"
        )
    out += render_sentence(fassungen, open_draft)
    if lapsed and open_draft:
        out.append(
            '<p class="lapsed problems">Vormerkung erloschen: der Agent hat nach deiner '
            "Vormerkung eine neue Fassung geschrieben. Prüfe sie und merke neu vor.</p>"
        )
    note = answer.get("note") or ""
    out.append(
        f'<details class="note-box"{" open" if note else ""}><summary>Notiz</summary>'
        f'<textarea class="note" rows="3" placeholder="Notiz zu {esc(label)}"{locked}>{esc(note)}</textarea></details>'
    )
    # The draft's own Belege first, under their own heading; the statements of
    # the store that may come along stand after them, set apart, so no Beleg of
    # this draft reads as belonging to one of them.
    belege = record.get("belege") or []
    out.append(
        f'<section class="own-belege"><h3 class="part-head">Belege dieses Vorschlags '
        f"({len(belege)})</h3>"
    )
    if not belege:
        out.append('<p class="none">Kein eigener Beleg.</p>')
    chosen = set(answer.get("belege") or [])
    for number, beleg in enumerate(belege, 1):
        out += render_beleg(number, beleg, chosen, locked, viewer)
    if record.get("derived_from"):
        out.append(
            '<p class="derivation">Abgeleitet aus '
            + ", ".join(esc(sid) for sid in record["derived_from"])
            + (f": {esc(record['derivation'])}" if record.get("derivation") else "")
            + "</p>"
        )
    if record.get("assessment"):
        out.append(f'<p class="assessment">{esc(record["assessment"])}</p>')
    out.append("</section>")
    out += render_similar(label, record, answer, statements, locked)
    out.append("</article>")
    return out


def render_formulation(record: dict, answer: dict, fassungen: list, lapsed: bool,
                       detached: bool = False) -> list:
    """One sentence box of a block: its label, its own vormerken, its Fassungen.

    An alternative carries "loslösen"; a detached one stands alone and has
    neither vormerken nor that button.
    """
    latest = fassungen[-1]
    made = record.get("alternative_of") if isinstance(record.get("alternative_of"), dict) else None
    enter = " checked" if answer.get("enter") and not lapsed else ""
    head = [f'<span class="f-label">{esc(record["label"])}</span>']
    if made:
        when = (made.get("at") or "").replace("T", " ").replace("Z", " UTC")
        kind = "Losgelöste Alternative" if detached else "Alternative"
        head.append(f'<span class="alt-when">{kind}, von dir an der Werkbank, {esc(when)}</span>')
    if not detached:
        head.append(
            f'<label class="mark"><input type="checkbox" data-mark="enter"{enter}> vormerken</label>'
        )
    if made and not detached:
        head.append(
            '<button type="button" class="detach" title="Als eigene Aussage mit eigenen '
            'Belegen vorbereiten">loslösen</button>'
        )
    anchor = f' id="{esc(record["label"])}"' if made else ""
    out = [
        f'<div class="formulation"{anchor} data-label="{esc(record["label"])}"'
        f' data-wording="{latest["wording"]}" data-lang="{esc(latest["text_lang"] or "de")}">',
        '<div class="formulation-head">' + "".join(head) + "</div>",
        f'<textarea class="statement sentence-edit" rows="2" aria-label="Satz {esc(record["label"])}, '
        f'aktuelle Fassung" data-saved="{esc(latest["text"] or "")}">{esc(latest["text"] or "")}</textarea>',
        f'<div class="fassung-state">{esc(describe_fassung(latest))}</div>',
        '<div class="fassung-conflict" role="status" hidden></div>',
    ]
    earlier = fassungen[:-1]
    out.append(
        f'<details class="fassungen"{"" if earlier else " hidden"}>'
        f"<summary>Frühere Fassungen ({len(earlier)})</summary>"
        '<ol class="fassungen-list">'
        + "".join(
            f'<li><span class="fassung-head">{esc(describe_fassung(f))}</span>'
            f'<span class="fassung-text">{esc(f["text"] or "")}</span></li>'
            for f in earlier
        )
        + "</ol></details>"
    )
    if lapsed:
        out.append(
            '<p class="lapsed problems">Vormerkung erloschen: der Agent hat nach deiner '
            "Vormerkung eine neue Fassung geschrieben. Prüfe sie und merke neu vor.</p>"
        )
    out.append("</div>")
    return out


def render_block(
    members: list, answers: dict, statements: dict, viewer: str,
    before: str | None, after: str | None, fassungen: dict, lapsed: set,
) -> list:
    """An open draft with its open alternatives: one block, one set of marks.

    Every formulation has its own sentence box, Fassungen and vormerken; the
    Belege, the similar statements and the note are the block's, marked once
    and written into every formulation's answer (L2, L6 "An alternative").
    """
    from door.waiting_wordings import history

    root = members[0]
    label = root["label"]
    shared = answers.get(label) or {}
    proposed = lists.proposed_words().get(root.get("proposed"), root.get("proposed") or "")
    out = [f'<article data-open id="{esc(label)}">', stepper(before, after)]
    out.append(
        f'<div class="id">{esc(label)}'
        + (f'<span class="status">{esc(proposed)}</span>' if proposed else "")
        + f'<span class="status f-count"{"" if len(members) > 1 else " hidden"}>{len(members)} Formulierungen</span>'
        + '<span class="saved"></span></div>'
    )
    out.append('<div class="block-grid">')
    out.append('<aside class="sentences" aria-label="Formulierungen dieses Vorschlags">')
    out.append('<div class="formulations">')
    for record in members:
        out += render_formulation(
            record, answers.get(record["label"]) or {},
            fassungen.get(record["label"]) or history(record, None),
            record["label"] in lapsed,
        )
    out.append("</div>")
    out.append('<div class="new-formulations"></div>')
    out.append(
        '<div class="plus-row"><button type="button" class="add-formulation" title="Weitere '
        'Formulierung mit denselben Belegen" aria-label="Weitere Formulierung">+</button></div>'
    )
    out.append(
        '<div class="sentence-bar block-bar"><button type="button" class="save-fassungen" disabled>'
        'Fassungen speichern</button><span class="block-state" role="status"></span></div>'
    )
    out.append("</aside>")
    out.append('<div class="reading">')
    note = shared.get("note") or ""
    out.append(
        f'<details class="note-box"{" open" if note else ""}><summary>Notiz</summary>'
        f'<textarea class="note" rows="3" placeholder="Notiz zu {esc(label)}">{esc(note)}</textarea></details>'
    )
    belege = root.get("belege") or []
    out.append(
        f'<section class="own-belege"><h3 class="part-head">Belege dieses Vorschlags '
        f"({len(belege)})</h3>"
    )
    if len(members) > 1:
        out.append(
            '<p class="alt-names">Gelten für alle Formulierungen dieses Vorschlags; '
            "angehakt wird einmal.</p>"
        )
    if not belege:
        out.append('<p class="none">Kein eigener Beleg.</p>')
    chosen = set(shared.get("belege") or [])
    for number, beleg in enumerate(belege, 1):
        out += render_beleg(number, beleg, chosen, "", viewer, anchor=f"{label}-beleg-{number}")
    if root.get("derived_from"):
        out.append(
            '<p class="derivation">Abgeleitet aus '
            + ", ".join(esc(sid) for sid in root["derived_from"])
            + (f": {esc(root['derivation'])}" if root.get("derivation") else "")
            + "</p>"
        )
    if root.get("assessment"):
        out.append(f'<p class="assessment">{esc(root["assessment"])}</p>')
    out.append("</section>")
    out += render_similar(label, root, shared, statements, "")
    out.append("</div></div>")
    out.append("</article>")
    return out


def render_detached(
    record: dict, answer: dict, fassungen: list, viewer: str,
    before: str | None, after: str | None,
) -> list:
    """A detached alternative: its sentence, its own note, its block's Belege to read.

    It waits for a research thread to make a draft of its own from it, with
    the Belege that carry its sentence (lists.py "detached").  So it has no
    vormerken and no Beleg marks; the note is where Owner pastes the passages,
    and the Belege of the draft it came from stand below, to read and to copy
    from, with their context.
    """
    label = record["label"]
    made = record.get("alternative_of") if isinstance(record.get("alternative_of"), dict) else {}
    origin = made.get("label") or ""
    note = answer.get("note") or ""
    out = [f'<article class="is-detached" data-open data-detached id="{esc(label)}">',
           stepper(before, after)]
    out.append(
        f'<div class="id">{esc(label)}<span class="status">losgelöst</span>'
        '<span class="saved"></span></div>'
    )
    out.append('<div class="block-grid">')
    out.append('<aside class="sentences" aria-label="Losgelöste Formulierung">')
    out.append('<div class="formulations">')
    out += render_formulation(record, {}, fassungen, False, detached=True)
    out.append("</div>")
    out.append(
        '<div class="sentence-bar block-bar"><button type="button" class="save-fassungen" disabled>'
        'Fassungen speichern</button><span class="block-state" role="status"></span></div>'
    )
    out.append("</aside>")
    out.append('<div class="reading">')
    out.append(
        f'<p class="alt-band">Losgelöst von <a href="#{esc(origin)}">{esc(origin)}</a>. '
        "Kopiere in die Notiz die Textstellen, die diesen Satz tragen, auch aus anderen Texten. "
        "Auf deinen Auftrag macht ein Agent daraus einen eigenen Entwurf mit genau den Belegen, "
        "die den Satz tragen; den prüfst und merkst du dann vor.</p>"
    )
    out.append(
        '<details class="note-box" open><summary>Notiz</summary>'
        f'<textarea class="note" rows="6" placeholder="Textstellen, die {esc(label)} tragen, '
        f'hier hineinkopieren">{esc(note)}</textarea></details>'
    )
    belege = record.get("belege") or []
    out.append(
        f'<section class="own-belege"><h3 class="part-head">Belege des Vorschlags {esc(origin)} '
        f"({len(belege)}), nur zum Lesen</h3>"
    )
    if not belege:
        out.append('<p class="none">Kein Beleg.</p>')
    for number, beleg in enumerate(belege, 1):
        out += render_beleg(number, beleg, set(), " disabled", viewer, anchor=f"{label}-beleg-{number}")
    out.append("</section></div></div>")
    out.append("</article>")
    return out


def group_blocks(records: list, entered: dict, detached=()) -> list:
    """Open drafts as blocks: each original with its open alternatives, in list order.

    A detached alternative is a block of its own.
    """
    roots = lists.block_roots([(0, r) for r in records], entered, detached)
    blocks: dict = {}
    for record in order_with_alternatives(records):
        blocks.setdefault(roots.get(record["label"], record["label"]), []).append(record)
    return list(blocks.values())


def order_with_alternatives(records: list) -> list:
    """Each draft followed by its alternatives, whatever their place in the block."""
    labels = {r["label"] for r in records}
    children: dict = {}
    for record in records:
        made_from = record.get("alternative_of")
        if isinstance(made_from, dict) and made_from.get("label") in labels:
            children.setdefault(made_from["label"], []).append(record)
    out: list = []

    def place(record):
        out.append(record)
        for child in children.get(record["label"], []):
            place(child)

    for record in records:
        made_from = record.get("alternative_of")
        if not (isinstance(made_from, dict) and made_from.get("label") in labels):
            place(record)
    return out


def render_list(view: dict) -> str:
    """One list: every draft with its marks, as the answers file holds them now."""
    from door.waiting_wordings import history as waiting_history

    name = view["name"]
    drafts = view["drafts"]
    answers = view["answers"]
    entered = view["entered"]
    changes = view.get("changes") or {"replaced": {}, "closed": {}}
    inactive = set(changes["replaced"]) | set(changes["closed"])
    open_drafts = order_with_alternatives(
        [r for r in drafts if r["label"] not in entered and r["label"] not in inactive]
    )
    history = [r for r in drafts if r["label"] in entered or r["label"] in inactive]
    out = [
        f'<header id="top"><h1>{esc(view["title"] or name)}</h1>',
        f'<p>Liste <span class="where">{esc(name)}</span> · {len(open_drafts)} offen · '
        f"{len(entered)} eingetragen · angezeigt {esc(view['moment'])} · "
        '<a href="/">alle Listen</a></p>',
    ]
    if view["problems"]:
        out.append('<ul class="problems">' + "".join(f"<li>{esc(p)}</li>" for p in view["problems"]) + "</ul>")
    lapsed = view.get("lapsed") or set()
    detached = set(view.get("detached") or ())
    blocks = group_blocks(open_drafts, entered, detached)
    nav = []
    for members in blocks:
        label = members[0]["label"]
        marked = any(
            (answers.get(m["label"]) or {}).get("enter") and m["label"] not in lapsed
            for m in members
        )
        more = f" +{len(members) - 1}" if len(members) > 1 else ""
        if label in detached:
            more = " (losgelöst)"
        nav.append(f'<a href="#{esc(label)}" class="{"marked" if marked else ""}">{esc(label)}{more}</a>')
    out.append('<nav><span class="nav-label">Entwürfe:</span> ' + " ".join(nav) + "</nav></header>")
    if open_drafts:
        out.append(
            f'<a class="control-link" data-review href="/kontrolle/{quote(name)}">Kontrollblick öffnen</a>'
            '<p class="review-save-status problems" role="status"></p>'
            '<div class="entry-flow"><p><b>1. Prüfen und vormerken.</b> '
            'Häkchen, Belegauswahl und Notizen speichern deine Bearbeitung. '
            'Den Satz eines Entwurfs kannst du hier ändern: „Fassungen speichern“ legt für '
            'jeden geänderten Satz eine neue Fassung an, die früheren bleiben im Verlauf. '
            'Mit „+“ unter den Sätzen legst du eine weitere Formulierung mit denselben Belegen '
            'an; jede Formulierung merkst du einzeln vor, die Belege hakst du einmal an. '
            'Ist eine Formulierung eine neue Aussage, die andere Belege braucht, klicke bei ihr '
            '„loslösen“: sie steht dann für sich, mit eigener Notiz für die tragenden '
            'Textstellen, und ein Agent macht auf deinen Auftrag einen eigenen Entwurf daraus. '
            'Die Aussagen bleiben dabei im Warteraum.</p>'
            '<p><b>2. Eintragen.</b> Im Kontrollblick mit allen ausgewählten Belegen trägt '
            '„Eintragen“ genau das ein, was er zeigt, jede Aussage in ihrer neuesten Fassung, '
            'als deine. Einen Agenten brauchst du dafür nicht; er trägt nur auf deinen '
            'ausdrücklichen Auftrag ein.</p></div>'
        )
    labels = [members[0]["label"] for members in blocks]
    fassungen = view.get("fassungen") or {}
    for at, members in enumerate(blocks):
        before = labels[at - 1] if at > 0 else None
        after = labels[at + 1] if at + 1 < len(labels) else None
        if members[0]["label"] in detached:
            record = members[0]
            out += render_detached(
                record, answers.get(record["label"]) or {},
                fassungen.get(record["label"]) or waiting_history(record),
                view["viewer"], before, after,
            )
            continue
        out += render_block(
            members, answers, view["statements"], view["viewer"],
            before, after, fassungen, lapsed,
        )
    if not open_drafts:
        out.append('<p class="none">Keine offenen Entwürfe.</p>')
    if history:
        out.append(f'<details class="history"><summary>Verlauf · {len(history)} erledigte oder ersetzte Entwürfe</summary>')
        for record in history:
            label = record["label"]
            replacement = changes["replaced"].get(label)
            reason = (
                f"ersetzt durch {replacement}" if replacement
                else f"geschlossen: {changes['closed'][label]}" if label in changes["closed"]
                else None
            )
            out += render_draft(
                record, answers.get(label) or {}, entered.get(label),
                view["statements"], view["viewer"], inactive_reason=reason,
                fassungen=fassungen.get(label),
            )
        out.append("</details>")
    out.append(
        '<div class="howto"><h2>Eintragen ist ein eigener Schritt</h2>'
        '<p>Das Vormerken und ein „fertig“ oder „gemacht“ lösen keine Übernahme aus. '
        'Eingetragen wird mit deinem Klick auf „Eintragen“ im Kontrollblick, oder auf '
        'deinen ausdrücklichen Auftrag durch einen Agenten.</p>'
        '<details><summary>Eintragen über die Kommandozeile</summary>'
        '<p>Nur nach deinem ausdrücklichen Auftrag an einen Agenten: zuerst die Vorschau '
        'prüfen, dann eintragen. Das Eintragen nennt den Stand dieser Seite und wird '
        'abgelehnt, wenn sich die Liste seither geändert hat.</p>'
        f"<code>{esc(view['enter_command'])}</code>"
        f"<code>{esc(view.get('write_command') or view['enter_command'] + ' --write')}</code></details></div>"
    )
    return page(view["title"] or name, "\n".join(out), list_name=name)


def render_eintragen(view: dict) -> list:
    """The one button: only with the whole selection, with the state the page shows."""
    if not view["entries"]:
        return []
    if view["attested_only"]:
        return [
            '<p class="eintragen-hint">Zum Eintragen '
            f'<a href="/kontrolle/{quote(view["name"])}?belege=alle">alle ausgewählten Belege '
            "anzeigen</a>: nur dort steht der Knopf, damit du siehst, was eingetragen wird.</p>"
        ]
    auswahl = [{"label": label, "wording": n} for label, n in (view.get("selection") or {}).items()]
    count = len(view["entries"])
    return [
        f'<div class="eintragen" data-list="{esc(view["name"])}"'
        f' data-stand="{esc(json.dumps(view["state"], sort_keys=True))}"'
        f' data-auswahl="{esc(json.dumps(auswahl))}">',
        '<button type="button" id="eintragen">Eintragen</button>',
        f"<span>trägt die {count} Aussage{'' if count == 1 else 'n'} genau so ein, wie sie hier "
        "stehen, jede in ihrer neuesten Fassung, als deine. Hat sich die Liste seit dem Laden "
        "dieser Seite geändert, wird nichts eingetragen.</span></div>",
        '<div id="eintrag-ergebnis" role="status"></div>',
    ]


def render_review(view: dict) -> str:
    name = quote(view["name"])
    attested_only = view["attested_only"]
    out = [
        '<header><h1>Kontrollblick</h1>',
        f'<p>{esc(view["title"])} · {len(view["entries"])} Aussagen zur Eintragung vorgemerkt</p>',
        f'<a class="control-link" href="/liste/{name}">Auswahl bearbeiten</a>',
        '<p>Ausgewählte Aussagen in ihrer neuesten Fassung und ihre Belege im Wortlaut. '
        'Eingetragen wird erst mit deinem Klick auf „Eintragen“ in der Ansicht aller '
        'ausgewählten Belege.</p>',
        '<nav>' + (
            '<b>Nur attestierte Aussagenbelege</b> · '
            f'<a href="/kontrolle/{name}?belege=alle">Alle ausgewählten Aussagenbelege</a>'
            if attested_only else
            f'<a href="/kontrolle/{name}">Nur attestierte Aussagenbelege</a> · '
            '<b>Alle ausgewählten Aussagenbelege</b>'
        ) + '</nav></header>',
    ]
    if view.get("lapsed"):
        out.append(
            '<p class="problems">Nicht dabei, weil deine Vormerkung erloschen ist (der Agent hat '
            "danach eine neue Fassung geschrieben): " + esc(", ".join(view["lapsed"]))
            + ". Prüfe sie in der Liste und merke neu vor.</p>"
        )
    out += render_eintragen(view)
    made_from = view.get("alternative_of") or {}
    block_of = view.get("block_of") or {}
    members: dict = {}
    for entry in view["entries"]:
        members.setdefault(block_of.get(entry["label"], entry["label"]), []).append(entry["label"])
    said = set()
    words = {2: "zwei", 3: "drei", 4: "vier", 5: "fünf"}
    for entry in view["entries"]:
        out.append(f'<article class="review-item" id="{esc(entry["label"])}">')
        root = block_of.get(entry["label"], entry["label"])
        together = members.get(root, [])
        if len(together) > 1 and root not in said:
            said.add(root)
            names = ", ".join(together[:-1]) + " und " + together[-1]
            out.append(
                f'<p class="alt-names">{esc(names)} werden als '
                f"{words.get(len(together), len(together))} Aussagen eingetragen, alle mit den "
                "Belegen des Vorschlags.</p>"
            )
        original = made_from.get(entry["label"])
        if original:
            out.append(f'<p class="alt-band">{esc(entry["label"])} · Alternative zu {esc(original)}</p>')
        out.append(f'<h2 class="verbatim">{esc(entry["text"])}</h2>')
        for statement in entry["statements"]:
            out.extend([
                '<div class="review-evidence">',
                f'<div class="source">{esc(statement["kind"])} · {esc(statement["id"])} · {esc(statement_state(statement))}</div>',
                f'<blockquote class="verbatim">{esc(statement["text"])}</blockquote></div>',
            ])
        for beleg in entry["belege"]:
            part = belege_view.beleg_parts(beleg)
            link = viewer_link(view["viewer"], beleg)
            out.extend([
                '<div class="review-evidence">',
                f'<div class="source">{esc(part["work"])} · {esc(part["pages"])}'
                + (f' · <a class="pdf" href="{esc(link)}" target="_blank" rel="noopener">im PDF ansehen ↗</a>' if link else "")
                + '</div>',
                f'<blockquote class="verbatim">{esc(part["text"])}</blockquote>',
            ])
            if not (part["context"] or {}).get("checked"):
                out.append('<p class="problems">Zitatprüfung nicht bestätigt. Bitte vor dem Eintragen prüfen.</p>')
            out.append('</div>')
        if entry["excluded"]:
            out.append(
                f'<p class="problems">{len(entry["excluded"])} ausgewählte Aussagenbelege sind nicht attestiert '
                'oder nicht verfügbar. Sie sind hier ausgeblendet, bleiben aber für die Übernahme ausgewählt.</p>'
            )
        if not entry["belege"] and not entry["statements"]:
            out.append('<p class="none">Keine Belege für diese Ansicht ausgewählt.</p>')
        out.append(f'<p><a href="/liste/{name}#{quote(entry["label"])}">Diese Auswahl bearbeiten</a></p></article>')
    if not view["entries"]:
        out.append('<p class="none">Keine Aussage zur Übernahme vorgemerkt.</p>')
    scripts = REVIEW_SCRIPT if (view["entries"] and not attested_only) else ""
    return page("Kontrollblick", "\n".join(out), scripts=scripts)


def json_body(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")
