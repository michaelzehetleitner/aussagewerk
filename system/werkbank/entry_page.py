"""The page `/neu`: a statement composed in the Beleg viewer, before Owner's click.

A shell and its script.  The record travels in the address's fragment,
`/neu#record=<base64url, no padding, of the UTF-8 JSON record>`, which never
reaches the server: the script decodes it, shows the sentence (editable: Owner
may correct it before entry), its language, its origin and its Belege, and
posts it to /api/neu/pruefen.  The Belege come back checked, with work,
printed pages and context, and are shown in the Werkbank's Beleg look
(door/belege_view.py, the same classes as a list page); similar statements
of the store come back as information.  Three buttons, one act: the waiting
room, attested, proposed (werkbank/entry.py).  A Beleg that does not verify
keeps the buttons closed and says why; a changed sentence closes them until
it is checked again; after one act every button stays closed.
"""

from __future__ import annotations

from . import pages

esc = pages.esc

STYLE = """
<style>
#text { width: 100%; font: inherit; font-size: 1.15rem; font-weight: 650; line-height: 1.45;
  padding: .5rem; color: var(--fg); background: var(--bg); border: 1px solid var(--rule);
  border-radius: 3px; }
#text[readonly] { border-color: transparent; }
.meta { font-size: .85rem; color: var(--muted); margin: .4rem 0 1.2rem; }
.meta select { font: inherit; color: var(--fg); background: var(--bg); }
.buttons { display: flex; flex-wrap: wrap; gap: .6rem; margin: .8rem 0; }
.buttons button, #pruefen { font: inherit; font-size: .9rem; padding: .45rem .9rem;
  border-radius: 4px; cursor: pointer; border: 1px solid var(--accent);
  background: var(--bg); color: var(--accent); }
.buttons button:disabled, #pruefen:disabled { opacity: .45; cursor: not-allowed; }
#stand { font-size: .85rem; color: var(--muted); }
#stand.warn, .result.warn { color: var(--warn); }
.result { margin: 1rem 0; padding: .8rem 1rem; border-left: 3px solid #3f8f6b;
  background: var(--context-bg); font-size: .95rem; }
.result a { color: var(--accent); }
.similar .none { font-size: .85rem; }
</style>
"""

ENTRY_SCRIPT = """
<script>
(function () {
  "use strict";
  var ZIELE = {warteraum: "In den Warteraum gegeben", attested: "Als attestiert eingetragen",
               proposed: "Als vorgeschlagen eingetragen"};
  var original = null, checkedFor = null, lastCheck = null, busy = false, done = false;
  var sitzung = newSession();
  var el = function (id) { return document.getElementById(id); };

  function newSession() {
    if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.prototype.map.call(bytes, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  }

  function decodeRecord(hash) {
    var match = /(?:^#|&)record=([A-Za-z0-9_-]+)(?:&|$)/.exec(hash || "");
    if (!match) throw new Error("Kein Datensatz in der Adresse: erwartet wird /neu#record=…");
    var b64 = match[1].replace(/-/g, "+").replace(/_/g, "/");
    while (b64.length % 4) b64 += "=";
    var binary = atob(b64), bytes = new Uint8Array(binary.length);
    for (var i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    var record = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes));
    if (!record || typeof record !== "object" || Array.isArray(record)) {
      throw new Error("Der Datensatz ist kein JSON-Objekt.");
    }
    return record;
  }

  function node(tag, className, text) {
    var n = document.createElement(tag);
    if (className) n.className = className;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }

  function current() {
    var record = {};
    Object.keys(original).forEach(function (key) { record[key] = original[key]; });
    record.text = el("text").value;
    record.text_lang = el("sprache").value;
    return record;
  }

  function ready() {
    return !busy && !done && lastCheck !== null && lastCheck.ok && !lastCheck.blocked &&
      checkedFor === JSON.stringify(current());
  }

  function setButtons() {
    var open = ready();
    Array.prototype.forEach.call(document.querySelectorAll("button[data-ziel]"), function (b) {
      b.disabled = !open;
    });
    el("pruefen").disabled = busy || done;
    el("text").readOnly = busy || done;
    el("sprache").disabled = busy || done;
  }

  function stand(text, warn) {
    var where = el("stand");
    where.textContent = text;
    where.className = warn ? "warn" : "";
  }

  function fail(text, problems) {
    var box = el("fehler");
    box.textContent = "";
    box.appendChild(node("b", null, text));
    (problems || []).forEach(function (p) { box.appendChild(node("div", null, p)); });
    box.hidden = false;
  }

  function post(url, body) {
    return fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Werkbank": "1"},
      body: JSON.stringify(body)
    }).then(function (response) {
      return response.json().then(function (answer) { return {ok: response.ok, body: answer}; });
    });
  }

  function belegView(item, number) {
    var box = node("details", "beleg");
    box.open = true;
    var head = node("summary", "source");
    head.appendChild(node("b", null, "Beleg " + number));
    head.appendChild(document.createTextNode(" · " + (item.work || "Werk noch nicht bestimmt") +
      " · " + (item.pages || "Seite noch nicht bestimmt")));
    if (item.viewer_link) {
      var link = node("a", "pdf", "im PDF ansehen ↗");
      link.href = item.viewer_link; link.target = "_blank"; link.rel = "noopener";
      head.appendChild(link);
    }
    box.appendChild(head);
    var context = item.context || {};
    if (context.pre) box.appendChild(node("div", "context pre", context.pre));
    box.appendChild(node("blockquote", null, item.quote || ""));
    if (context.post) box.appendChild(node("div", "context post", context.post));
    if (item.locator) box.appendChild(node("div", "locator", item.locator));
    var verdict;
    if (item.verified === undefined) verdict = node("div", "check", "noch nicht geprüft");
    else if (item.verified) verdict = node("div", "check ok", "Zitat an dieser Stelle von cite() bestätigt");
    else verdict = node("div", "check warn", "NICHT bestätigt: " + (item.reason || ""));
    box.appendChild(verdict);
    (item.problems || []).forEach(function (p) {
      if (item.verified) box.appendChild(node("div", "check warn", p));
    });
    if (context.problem) box.appendChild(node("div", "check", "Kontext: " + context.problem));
    return box;
  }

  function showBelege(items) {
    var where = el("belege");
    where.textContent = "";
    items.forEach(function (item, at) { where.appendChild(belegView(item, at + 1)); });
  }

  function rawBelege(record) {
    return (record.belege || []).map(function (b) {
      return {quote: b.quote || "", locator: "doc " + b.doc_id + " · " + b.text_start + "–" + b.text_end};
    });
  }

  function showSimilar(items) {
    var where = el("aehnliche");
    where.textContent = "";
    where.appendChild(node("div", "head", "Ähnliche Aussagen im Aussagewerk — zur Information"));
    if (!items.length) where.appendChild(node("div", "none", "Keine gefunden (Wortsuche im Aussagewerk)."));
    items.forEach(function (s) {
      var line = node("div", null);
      line.appendChild(node("b", null, (s.mark === "same" ? "≡ " : "≈ ") + s.id));
      line.appendChild(document.createTextNode(" (" + s.status + ") " + s.text));
      if (s.note) line.appendChild(node("span", "choice-note", s.note));
      where.appendChild(line);
    });
    where.hidden = false;
  }

  function check() {
    var record = current();
    busy = true; setButtons();
    el("fehler").hidden = true;
    stand("Prüfe die Belege im Belegwerk …");
    return post("/api/neu/pruefen", {record: record}).then(function (answer) {
      busy = false;
      if (!answer.ok) {
        lastCheck = null; setButtons();
        stand("Prüfung nicht möglich.", true);
        fail(answer.body.error || "Prüfung fehlgeschlagen", answer.body.problems);
        return;
      }
      lastCheck = answer.body;
      checkedFor = JSON.stringify(record);
      if (lastCheck.belege.length) showBelege(lastCheck.belege);
      showSimilar(lastCheck.similar || []);
      if (lastCheck.blocked) {
        stand("Eintragen gesperrt: nicht jeder Beleg ist bestätigt.", true);
        fail("Eintragen gesperrt.", lastCheck.problems);
      } else {
        stand("Jeder Beleg ist bestätigt. Ein Klick unten ist ein Akt.");
      }
      setButtons();
    }).catch(function (error) {
      busy = false; lastCheck = null; setButtons();
      stand("Prüfung nicht möglich.", true);
      fail("Die Werkbank antwortet nicht: " + error);
    });
  }

  function showResult(result) {
    var box = el("ergebnis");
    box.textContent = "";
    box.className = "result";
    var head = ZIELE[result.ziel] + (result.wiederholt ? " (zweiter Klick: kein neuer Akt)" : "");
    box.appendChild(node("div", null, head));
    if (result.ziel === "warteraum") {
      var line = node("div", null, "Liste " + result.liste + " · ");
      var link = node("a", null, "an der Werkbank öffnen");
      link.href = result.draft_url || result.werkbank_url;
      line.appendChild(link);
      box.appendChild(line);
    } else {
      var s = result.statement;
      box.appendChild(node("div", null, s.id + " · " + s.status));
      box.appendChild(node("p", "statement", s.text));
      (s.belege || []).forEach(function (b, at) {
        box.appendChild(node("div", "source", "Beleg " + (at + 1) + " · " + b.work + " · S. " +
          (b.printed_pages || []).join("–")));
      });
    }
    box.hidden = false;
  }

  function enter(ziel) {
    if (!ready()) return;
    busy = true; setButtons();
    stand("Die Tür trägt ein …");
    return post("/api/neu/eintragen", {record: current(), ziel: ziel, sitzung: sitzung})
      .then(function (answer) {
        busy = false;
        if (!answer.ok) {
          setButtons();
          stand("Nicht eingetragen.", true);
          fail(answer.body.error || "Nicht eingetragen", answer.body.problems);
          return;
        }
        done = true; setButtons();
        stand("Erledigt.");
        showResult(answer.body);
      }).catch(function (error) {
        busy = false; setButtons();
        stand("Nicht eingetragen.", true);
        fail("Die Werkbank antwortet nicht: " + error);
      });
  }

  function start() {
    try {
      original = decodeRecord(window.location.hash);
    } catch (error) {
      fail("Diese Übergabe lässt sich nicht lesen.", [String(error.message || error)]);
      return;
    }
    el("text").value = typeof original.text === "string" ? original.text : "";
    el("sprache").value = original.text_lang === "en" ? "en" : "de";
    el("herkunft").textContent = original.origin || "keine Herkunft angegeben";
    showBelege(rawBelege(original));
    el("aussage").hidden = false;
    el("text").addEventListener("input", function () {
      if (lastCheck && checkedFor !== JSON.stringify(current())) {
        stand("Satz geändert — bitte erneut prüfen.", true);
      }
      setButtons();
    });
    el("sprache").addEventListener("change", function () { setButtons(); });
    el("pruefen").addEventListener("click", function () { check(); });
    Array.prototype.forEach.call(document.querySelectorAll("button[data-ziel]"), function (b) {
      b.addEventListener("click", function () { enter(b.dataset.ziel); });
    });
    setButtons();
    return check();
  }

  window.werkbankNeu = {decodeRecord: decodeRecord, start: start, session: function () { return sitzung; }};
  // A second hand-over into the same tab changes only the fragment, and the
  // browser does not load the page again: load it, so the new record gets a
  // page of its own (and a session of its own).
  window.addEventListener("hashchange", function () { window.location.reload(); });
  start();
})();
</script>
"""


def render_entry_page(store_label: str) -> str:
    """The shell of /neu; everything it shows comes from the fragment and the check."""
    body = "\n".join([
        STYLE,
        '<header id="top"><h1>Neue Aussage</h1>',
        f'<p>Aus dem Beleg-Viewer übergeben · <span class="where">{esc(store_label)}</span> · '
        '<a href="/">alle Listen</a></p></header>',
        '<div id="fehler" class="problems" role="alert" hidden></div>',
        '<section id="aussage" hidden>',
        '<p class="meta"><label for="text">Satz — du kannst ihn vor dem Eintragen berichtigen.</label></p>',
        '<textarea id="text" rows="3"></textarea>',
        '<p class="meta">Sprache <select id="sprache"><option value="de">Deutsch (de)</option>'
        '<option value="en">Englisch (en)</option></select> · Herkunft: <span id="herkunft"></span></p>',
        '<div id="belege"></div>',
        '<div id="aehnliche" class="similar" hidden></div>',
        '<p><span id="stand"></span></p>',
        '<button type="button" id="pruefen">Erneut prüfen</button>',
        '<div class="entry-flow"><p><b>Eintragen.</b> Ein Klick ist ein Akt. Die Tür prüft '
        'jeden Beleg noch einmal, bevor sie schreibt.</p>',
        '<div class="buttons">',
        '<button type="button" data-ziel="warteraum" disabled>In den Warteraum</button>',
        '<button type="button" data-ziel="attested" disabled>Als attestiert eintragen</button>',
        '<button type="button" data-ziel="proposed" disabled>Als vorgeschlagen eintragen</button>',
        "</div>",
        "<p>Warteraum: eine Liste mit diesem einen Entwurf, zum Formen an der Werkbank. "
        "Attestiert: deine Aussage, beglaubigt bei der Eintragung. Vorgeschlagen: deine "
        "Aussage, zur späteren Entscheidung im Eingang.</p></div>",
        '<div id="ergebnis" role="status" hidden></div>',
        "</section>",
        ENTRY_SCRIPT,
    ])
    return pages.page("Neue Aussage", body)
