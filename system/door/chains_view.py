"""chains_view — the picture of a net, as one self-contained HTML page.

PROVISIONAL, with door/chains.py.  The page is written into tmp/ on request
and stored nowhere else; every viewing computes its own layout.  D3 (loaded
from cdnjs) draws either two-dimensional islands with weak word attraction,
or the statements following from the seeds in ordered derivation stages.
Two-finger swipe or mouse drag pans the unbounded canvas, pinch zooms.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path


def file_stem(answer: dict, moment: datetime) -> str:
    names = "-".join(re.sub(r"[^\w]+", "_", g["name"]).strip("_").lower() for g in answer["groups"])
    return f"chains-{names[:60]}-{moment:%Y%m%d-%H%M%S}"


def render_html(answer: dict) -> str:
    title = ", ".join(g["name"] for g in answer["groups"])
    return (
        PAGE.replace("__TITLE__", title.replace("&", "&amp;").replace("<", "&lt;"))
        .replace("__DATA__", json.dumps(answer, ensure_ascii=False).replace("</", "<\\/"))
    )


def write_page(answer: dict, directory: Path, moment: datetime | None = None) -> Path:
    moment = moment or datetime.now()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{file_stem(answer, moment)}.html"
    path.write_text(render_html(answer), encoding="utf-8")
    return path


PAGE = """<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<title>Ketten · __TITLE__</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js"></script>
<style>
  :root { --ink:#1a202c; --muted:#718096; --line:#cbd5e0; --bg:#ffffff; --panel:#f7fafc; }
  html, body { height:100%; }
  body { margin:0; font: 14px/1.4 -apple-system, "Helvetica Neue", Arial, sans-serif; color:var(--ink); background:var(--bg); overflow:hidden; }
  header { padding:12px 18px 8px; border-bottom:1px solid var(--line); }
  h1 { font-size:17px; margin:0 0 6px; }
  .facts { color:var(--muted); }
  .facts b { color:var(--ink); font-weight:600; }
  .verdict { margin-top:6px; font-weight:600; }
  .modes { margin-top:8px; display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
  .modes > button { font: inherit; padding:4px 10px; border:1px solid var(--line); background:#fff; border-radius:5px; cursor:pointer; }
  .modes > button.on { background:#1a202c; color:#fff; border-color:#1a202c; }
  .modes > button:disabled { opacity:0.45; cursor:not-allowed; }
  .modes > button[hidden], .legend [hidden] { display:none; }
  .view-switch { display:inline-flex; align-items:center; padding:3px; border:1px solid var(--line); border-radius:999px; background:#edf2f7; }
  .view-switch button { font:inherit; padding:5px 13px; border:0; border-radius:999px; background:transparent; color:#4a5568; cursor:pointer; }
  .view-switch button.on { background:#1a202c; color:#fff; box-shadow:0 1px 3px #1a202c33; }
  .view-switch button:focus-visible { outline:2px solid #2b6cb0; outline-offset:2px; }
  .modes .what { color:var(--muted); font-size:13px; }
  .legend { display:flex; flex-wrap:wrap; gap:14px; margin-top:8px; font-size:13px; color:var(--muted); align-items:center; }
  .legend span { display:inline-flex; align-items:center; gap:5px; }
  .dot { width:11px; height:11px; border-radius:50%; display:inline-block; border:1.5px solid #2d3748; }
  .ln { width:26px; height:0; border-top:2px solid #718096; display:inline-block; }
  main { display:grid; grid-template-columns: 1fr 360px; }
  #graph { position:relative; overflow:hidden; touch-action:none; background: radial-gradient(circle, #e2e8f0 1px, transparent 1px) 0 0 / 28px 28px; }
  svg { width:100%; height:100%; display:block; }
  #panel { border-left:1px solid var(--line); padding:14px 16px; background:var(--panel); overflow:auto; }
  #panel h2 { font-size:14px; margin:0 0 6px; }
  #panel .id { font-family: ui-monospace, Menlo, monospace; color:var(--muted); }
  #panel .text { font-size:15px; margin:6px 0 10px; }
  #panel .phrase { margin:8px 0 2px; font-weight:600; font-size:13px; }
  #panel .lk { margin:0 0 3px 10px; font-size:13px; }
  #panel .lk a { color:#2b6cb0; text-decoration:none; cursor:pointer; }
  #panel .hint { color:var(--muted); font-size:13px; }
  .tip { position:absolute; pointer-events:none; background:#1a202c; color:#fff; padding:6px 9px; border-radius:5px; font-size:13px; max-width:420px; display:none; z-index:2; }
  .pole-label { font-size:12px; fill:#718096; font-weight:600; }
  circle.node, rect.hub { cursor:pointer; }
  .hub-label { font-size:9px; fill:#2c7a7b; }
  .dim { opacity:0.12; }
  g.node.origin circle { stroke:#111827; stroke-width:3.5; }
  g.node.frontier circle { stroke:#6b46c1; stroke-width:2.6; }
  line.active-edge { stroke-width:2.6; stroke-opacity:0.95; }
</style></head>
<body>
<header>
  <h1>Ketten · Aussagen als Kreise, Verbindungen als Linien · __TITLE__</h1>
  <div class="facts" id="facts"></div>
  <div class="verdict" id="verdict"></div>
  <div class="modes">
    <div class="view-switch" role="group" aria-label="Anordnung">
      <button id="mode-chain" type="button" aria-pressed="true">Inseln</button>
      <button id="mode-tree" type="button" aria-pressed="false">Stufen</button>
    </div>
    <button id="fit">Alles zeigen</button>
    <button id="hubs">Brücken: aus</button>
    <button id="stripes" class="on">Türkis: Wortgrenzen</button>
    <span class="what" id="what"></span>
  </div>
  <div class="legend" id="legend"></div>
</header>
<main>
  <div id="graph"><svg id="svg"></svg><div class="tip" id="tip"></div></div>
  <aside id="panel"><h2>Aussage</h2><div class="hint">Unbegrenzte Fläche: mit zwei Fingern wischen (oder mit der Maus ziehen) verschiebt, Pinch/Spread zoomt. „Inseln“ zeigt das ganze Netz. „Stufen“ zeigt nur die Saat und was aus ihr folgt, nach Ableitungsschritten geordnet. Kreis anfahren: Wortlaut. Einmal auf einen Kreis klicken: sein ganzer verbundener Bereich wird hervorgehoben. Weitere Klicks auf denselben Kreis zeigen die Nachbarschaft bis 1, 2, 3 und mehr Verbindungsschritten; danach beginnt es wieder mit dem ganzen Bereich. Ids im Text sind anklickbar. Kreise lassen sich ziehen. Leere Fläche anklicken: alles zurück. In der Inselansicht erscheinen gleiche Wörter ohne vermittelnden Punkt als gepunktete Linien direkt zwischen Aussagen. „Brücken“ zeigt gruppenübergreifend gleiche Wörter, dann alle gleichen Wörter und schließlich keine vermittelnden Punkte. „Türkis“ blendet die türkisen Stücke der Kreise aus. Beide Schalter gelten nur für „Inseln“. Saat ohne Verbindung wird nicht gezeichnet; die Kopfzeile zählt sie.</div></aside>
</main>
<script type="application/json" id="data">__DATA__</script>
<script>
(function () {
  const data = JSON.parse(document.getElementById("data").textContent);
  const groups = data.groups.map(g => g.name);
  const COLORS = ["#2b6cb0", "#dd6b20", "#2f855a", "#b83280", "#975a16", "#6b46c1"], WORD = "#38b2ac", CHAIN_ONLY = "#a0aec0";
  const colorIndex = g => groups.indexOf(g) % COLORS.length;
  // The wedges of a statement's circle : equal pieces, read
  // around the circle as a path.  First one piece per group its island is
  // reached from over stored links, in that group's colour; then, when it
  // borders on other groups through a shared word only, one turquoise piece
  // and one piece per bordered group in that group's colour.  So blue,
  // turquoise, orange in thirds: reached from blue, bordering orange by a
  // word.  Blue and orange in halves: reached from both over stored links.
  const wedgesOf = (n, withWords) => {
    const pieces = (n.reached_from || []).map(g => ({ fill: COLORS[colorIndex(g)] }));
    if (withWords && (n.word_linked_to || []).length) {
      pieces.push({ fill: WORD });
      n.word_linked_to.forEach(g => pieces.push({ fill: COLORS[colorIndex(g)] }));
    }
    return pieces.length ? pieces : [{ fill: CHAIN_ONLY }];
  };
  const byId = new Map(data.nodes.map(n => [n.id, n]));
  const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

  // Was aus einer Aussage folgt: entlang der Verbindungen, mit denen eine
  // Aussage auf einer anderen ruht, von der Stütze zur gestützten Aussage.
  const follows = new Map();
  data.edges.forEach(e => { if (e.rests_on) { if (!follows.has(e.to)) follows.set(e.to, []); follows.get(e.to).push(e.from); } });
  const closure = (roots) => { const seen = new Set(roots); const q = [...roots]; for (const x of q) (follows.get(x) || []).forEach(y => { if (!seen.has(y)) { seen.add(y); q.push(y); } }); return seen; };
  const derivable = {}; data.groups.forEach(g => { const c = closure(g.seeds); derivable[g.name] = [...c].filter(id => !(byId.get(id) || {groups: []}).groups.includes(g.name)).length; });

  // Kopf
  const C = data.counts, facts = ["<b>Gesamtnetz</b>"];
  data.groups.forEach(g => facts.push(`<b>${esc(g.name)}</b>: <b>${g.seeds.length}</b> Saat · daraus folgen <b>${derivable[g.name]}</b> weitere`));
  facts.push(`nur über die Kette dazu: <b>${C.chain_only}</b>`, `über gespeicherte Verbindungen verkettet: <b>${C.linked}</b>`, `gespeicherte Linien: <b>${C.edges}</b>`);
  facts.push(`gespeicherte Verbindungsgruppen: <b>${C.islands}</b> (Größen ${data.components.map(c => c.size).join(", ") || "–"})`, `Saat ohne Verbindung: <b>${C.unlinked_seeds}</b>`);
  facts.push(`geteilte Wörter: <b>${C.shared_words}</b>`, `mit Wortgleichheit <b>${C.islands_with_words}</b> Verbindungsgruppen, <b>${C.unlinked_seeds_with_a_shared_word}</b> der unverbundenen Saat-Aussagen hängen so an anderen`);
  document.getElementById("facts").innerHTML = facts.join(" · ");
  const V = data.verdict;
  const verdictText = (connected, meeting) => groups.length > 1
    ? (connected
        ? `${groups.join(" und ")} hängen zusammen: ${meeting} Verbindungsgruppe(n) enthalten Saat jeder Gruppe.`
        : `${groups.join(" und ")} sind getrennt: keine Verbindungsgruppe enthält Saat jeder Gruppe.`)
    : "";
  const verdictLines = [
    verdictText(V.connected, V.components_with_every_group),
    groups.length > 1 && data.shared_words.length ? "Mit Wortgleichheit: " + verdictText(V.connected_with_words, V.components_with_every_group_with_words) : "",
  ].filter(Boolean);
  document.getElementById("verdict").textContent = verdictLines.length ? "Gesamtnetz: " + verdictLines.join(" — ") : "";
  const legend = document.getElementById("legend");
  const item = (html, onlyChain = false) => { const s = document.createElement("span"); s.innerHTML = html; s.classList.toggle("chain-only", onlyChain); legend.appendChild(s); };
  groups.forEach((g, i) => item(`<i class="dot" style="background:${COLORS[i % COLORS.length]}"></i> aus der Saat „${esc(g)}“ über gespeicherte Verbindungen erreichbar`));
  if (groups.length > 1) item(`<i class="dot" style="background:conic-gradient(${COLORS[0]} 0 50%, ${COLORS[1 % COLORS.length]} 50% 100%)"></i> aus mehreren Gruppen: gleiche Tortenstücke`);
  item(`<i class="dot" style="background:conic-gradient(${COLORS[0]} 0 33.3%, ${WORD} 33.3% 66.6%, ${COLORS[1 % COLORS.length]} 66.6% 100%)"></i> eigene Farbe, Türkis, fremde Farbe: aus der eigenen Gruppe erreichbar, nur über ein gleiches Wort an die fremde grenzend`, true);
  item(`<i class="dot" style="background:${CHAIN_ONLY}"></i> aus keiner Saat erreichbar`, true);
  item(`<i class="dot" style="background:#fff;border-style:dashed"></i> gestrichelter Rand: geparkt/verworfen/kein Datensatz`);
  item(`<i class="ln"></i> abgeleitet aus`);
  item(`<i class="ln" style="border-top-style:dashed"></i> gestützt durch`);
  item(`<i class="ln" style="border-top-color:#c53030"></i> widerspricht`);
  item(`<i class="ln" style="border-top-style:dotted"></i> qualifiziert`);
  item(`<i class="ln" style="border-top-width:1px;border-top-color:#a0aec0"></i> Bestandteil / Zusammenführung`);
  item(`<i class="dot" style="border-radius:0;background:#b2f5ea;border-color:#2c7a7b"></i><i class="ln" style="border-top-style:dotted;border-top-color:#2c7a7b"></i> gleiches Wort: direkt oder über einen Kasten (kein gespeicherter Link)`, true);

  const svgEl = document.getElementById("svg");
  const svg = d3.select(svgEl);
  const tip = document.getElementById("tip"), panel = document.getElementById("panel");
  const panelWelcome = panel.innerHTML;

  // Die Fläche: unbegrenzt.  Wischen mit zwei Fingern (Rad ohne Taste) und
  // Ziehen mit der Maus verschieben; Pinch/Spread (Rad mit ctrl in Chrome und
  // Firefox, Gestenereignisse in Safari, zwei Finger auf dem Touchscreen) zoomt.
  const world = svg.append("g").attr("id", "world");
  const zoom = d3.zoom().scaleExtent([0.05, 8])
    .filter(ev => !ev.button && ev.type !== "wheel" && ev.type !== "dblclick")
    .on("zoom", ev => world.attr("transform", ev.transform));
  svg.call(zoom);
  let gestureActive = false, gestureScale = 1;
  svgEl.addEventListener("wheel", ev => {
    ev.preventDefault();
    const [x, y] = d3.pointer(ev, svgEl);
    if ((ev.ctrlKey || ev.metaKey) && !gestureActive) {
      zoom.scaleBy(svg, Math.pow(2, -ev.deltaY * 0.01), [x, y]);
    } else if (!gestureActive) {
      const k = d3.zoomTransform(svgEl).k;
      zoom.translateBy(svg, -ev.deltaX / k, -ev.deltaY / k);
    }
  }, { passive: false });
  svgEl.addEventListener("gesturestart", ev => { ev.preventDefault(); gestureActive = true; gestureScale = 1; });
  svgEl.addEventListener("gesturechange", ev => { ev.preventDefault(); const [x, y] = d3.pointer(ev, svgEl); zoom.scaleBy(svg, ev.scale / gestureScale, [x, y]); gestureScale = ev.scale; });
  svgEl.addEventListener("gestureend", ev => { ev.preventDefault(); gestureActive = false; });

  const fit = () => {
    const box = svgEl.getBoundingClientRect(), b = world.node().getBBox();
    if (!b.width || !b.height) return;
    const k = Math.min((box.width - 40) / b.width, (box.height - 40) / b.height, 1.6);
    const tx = (box.width - b.width * k) / 2 - b.x * k, ty = (box.height - b.height * k) / 2 - b.y * k;
    svg.transition().duration(300).call(zoom.transform, d3.zoomIdentity.translate(tx, ty).scale(k));
  };
  document.getElementById("fit").addEventListener("click", fit);
  const params = new URLSearchParams(location.search);
  const HUB_MODES = ["off", "bridges", "all"];
  const HUB_WORDS = { off: "Brücken: aus", bridges: "Brücken: +Wörter", all: "Brücken: alle" };
  let sim = null, hubsMode = HUB_MODES.includes(params.get("hubs")) ? params.get("hubs") : "off", stripesOn = params.get("stripes") !== "off", currentMode = "chain";
  const showHubMode = () => { const b = document.getElementById("hubs"); b.textContent = HUB_WORDS[hubsMode]; b.classList.toggle("on", hubsMode !== "off"); };
  showHubMode();
  document.getElementById("stripes").classList.toggle("on", stripesOn);
  document.getElementById("hubs").addEventListener("click", () => { hubsMode = HUB_MODES[(HUB_MODES.indexOf(hubsMode) + 1) % HUB_MODES.length]; showHubMode(); build(currentMode); });
  document.getElementById("stripes").addEventListener("click", () => { stripesOn = !stripesOn; document.getElementById("stripes").classList.toggle("on", stripesOn); build(currentMode); });

  function subset(mode) {
    if (mode === "chain") return { nodes: data.nodes, edges: data.edges, depth: null };
    // Baum: die Saat und alles, was aus ihr folgt; Tiefe = längster Weg von
    // einer Saat-Aussage, damit die Spalten wie Ableitungsstufen lesen.
    const roots = data.nodes.filter(n => n.groups.length).map(n => n.id);
    const inTree = closure(roots);
    const nodes = data.nodes.filter(n => inTree.has(n.id));
    const edges = data.edges.filter(e => inTree.has(e.from) && inTree.has(e.to));
    const depth = new Map(nodes.map(n => [n.id, 0]));
    const parents = new Map();
    edges.forEach(e => { if (e.rests_on) { if (!parents.has(e.from)) parents.set(e.from, []); parents.get(e.from).push(e.to); } });
    for (let pass = 0; pass < nodes.length; pass++) {
      let changed = false;
      nodes.forEach(n => { (parents.get(n.id) || []).forEach(p => { if (depth.get(p) + 1 > depth.get(n.id) && depth.get(p) + 1 < nodes.length) { depth.set(n.id, depth.get(p) + 1); changed = true; } }); });
      if (!changed) break;
    }
    return { nodes, edges, depth };
  }

  function build(mode) {
    currentMode = mode;
    [["mode-chain", "chain"], ["mode-tree", "tree"]].forEach(([id, value]) => {
      const button = document.getElementById(id), active = mode === value;
      button.classList.toggle("on", active);
      button.setAttribute("aria-pressed", String(active));
    });
    ["hubs", "stripes"].forEach(id => { const button = document.getElementById(id); button.disabled = mode !== "chain"; button.hidden = mode !== "chain"; });
    legend.querySelectorAll(".chain-only").forEach(item => { item.hidden = mode !== "chain"; });
    const sub = subset(mode);
    document.getElementById("what").textContent = mode === "chain"
      ? "ganze Ketten als zweidimensionale Inseln; gespeicherte Verbindungen formen die Inseln, gemeinsame Wörter ziehen schwach"
      : "nur die Saat und was aus ihr folgt; jede Ableitungsstufe in einer eigenen Spalte";
    if (sim) sim.stop();
    sim = null;
    world.selectAll("*").remove();
    panel.innerHTML = panelWelcome;
    tip.style.display = "none";
    const mainH = Math.max(200, window.innerHeight - document.querySelector("header").offsetHeight);
    ["main", "#graph", "#panel", "#svg"].forEach(sel => { document.querySelector(sel).style.height = mainH + "px"; });
    const box = svgEl.getBoundingClientRect();
    const W = Math.max(900, box.width), H = Math.max(520, box.height);

    const degree = new Map();
    sub.edges.forEach(e => { degree.set(e.from, (degree.get(e.from)||0)+1); degree.set(e.to, (degree.get(e.to)||0)+1); });
    // Wortgleichheit: sichtbare Wörter bekommen Kästen und Speichen;
    // ausgeblendete Wörter direkte, nach Aussagepaar gebündelte Linien.
    const inSub = new Set(sub.nodes.map(n => n.id));
    // Das Fragewort selbst tragen alle Treffer der Frage; es bekommt keinen Knoten.
    const sharedWords = mode === "chain" ? data.shared_words.filter(w => !w.question_word) : [];
    const chosen = hubsMode === "all" ? sharedWords : hubsMode === "bridges" ? sharedWords.filter(w => w.bridge) : [];
    const hiddenWords = sharedWords.filter(w => !chosen.includes(w));
    const hubs = chosen.map(w => ({ id: "W:" + w.key, hub: true, word: w.word, ids: w.ids.filter(id => inSub.has(id)), groups: [], links: [] }))
      .filter(h => h.ids.length >= 2);
    const spokes = [];
    hubs.forEach(h => h.ids.forEach(id => { spokes.push({ source: h.id, target: id, type: "same_word" }); degree.set(id, (degree.get(id)||0)+1); }));
    const pairWords = words => {
      const pairs = new Map();
      words.forEach(w => {
        const ids = w.ids.filter(id => inSub.has(id));
        for (let i = 0; i < ids.length; i++) for (let j = i + 1; j < ids.length; j++) {
          const [a, b] = ids[i] < ids[j] ? [ids[i], ids[j]] : [ids[j], ids[i]];
          const key = JSON.stringify([a, b]);
          if (!pairs.has(key)) pairs.set(key, { source: a, target: b, type: "same_word", words: [], weight: 0 });
          const pair = pairs.get(key);
          pair.words.push(w.word);
          pair.weight += 1 / (ids.length - 1);
        }
      });
      return [...pairs.values()];
    };
    const wordEdges = pairWords(hiddenWords);
    wordEdges.forEach(e => { degree.set(e.source, (degree.get(e.source)||0)+1); degree.set(e.target, (degree.get(e.target)||0)+1); });
    const wordForces = pairWords(sharedWords).map(e => ({ source: e.source, target: e.target, type: e.type, weight: e.weight }));
    // Nur, was mindestens eine Verbindung oder ein geteiltes Wort hat: eine
    // Aussage ganz für sich ist kein Glied einer Kette und wird nicht gezeichnet.
    const nodes = sub.nodes.filter(n => degree.has(n.id)).map(n => Object.assign({}, n)).concat(hubs);
    if (mode === "tree") document.getElementById("what").textContent += ` · ${nodes.length} Aussagen gezeichnet`;
    const unshown = g => sub.nodes.filter(n => !degree.has(n.id) && n.groups.includes(g)).length;
    const storedEdges = sub.edges.map(e => ({ source: e.rests_on ? e.to : e.from, target: e.rests_on ? e.from : e.to, type: e.link_type, rests_on: e.rests_on }));
    const edges = storedEdges.concat(spokes, wordEdges);
    const guides = world.append("g"), g = world.append("g");

    // Die Gruppen geben die lockere Links-rechts-Ordnung vor. Ihre Inseln
    // und Ableitungsstufen bekommen darunter je eigene zweidimensionale Orte.
    const poleX = i => groups.length === 1 ? W / 2 : W - 120 - i * (W - 240) / (groups.length - 1);
    const tripleX = W / 2;
    const sideOf = gs => gs.length ? gs.reduce((a, g) => a + poleX(groups.indexOf(g)), 0) / gs.length : W / 2;
    const dirOf = x => x < W / 2 - 1 ? 1 : x > W / 2 + 1 ? -1 : 0;
    const parent = new Map(nodes.map(n => [n.id, n.id]));
    const find = x => { while (parent.get(x) !== x) { parent.set(x, parent.get(parent.get(x))); x = parent.get(x); } return x; };
    edges.forEach(e => { if (e.type === "same_word") return; const a = find(e.source), b = find(e.target); if (a !== b) parent.set(a, b); });
    const comps = new Map();
    nodes.forEach(n => { if (n.hub) return; const k = find(n.id); if (!comps.has(k)) comps.set(k, { nodes: [], groups: new Set() }); const c = comps.get(k); c.nodes.push(n); n.comp = c; n.groups.forEach(gr => c.groups.add(gr)); });
    const byNode = new Map(nodes.map(n => [n.id, n]));
    nodes.forEach(n => { if (n.hub) return; n.triple = mode === "chain" && wedgesOf(n, true).length === 3; n.pole = n.triple ? tripleX : n.groups.length ? sideOf(n.groups) : sideOf([...n.comp.groups]); n.dir = dirOf(n.pole); });
    hubs.forEach(h => { const carriers = h.ids.map(id => byNode.get(id)).filter(Boolean); h.pole = carriers.reduce((a, c) => a + c.pole, 0) / Math.max(1, carriers.length); h.dir = dirOf(h.pole); h.comp = null; });
    edges.forEach(e => { e.source = byNode.get(e.source); e.target = byNode.get(e.target); });
    wordForces.forEach(e => { e.source = byNode.get(e.source); e.target = byNode.get(e.target); });

    const strokeOf = e => e.type === "contradicts" ? "#c53030" : e.type === "same_word" ? "#2c7a7b" : (e.type === "components" || e.type === "merge_candidate") ? "#a0aec0" : "#718096";
    const dashOf = e => e.type === "supports" ? "6,4" : e.type === "qualifies" ? "2,3" : e.type === "merge_candidate" ? "3,3" : e.type === "same_word" ? (e.words ? "2,5" : "1,4") : null;
    const line = g.append("g").selectAll("line").data(edges).join("line")
      .attr("stroke", strokeOf).attr("stroke-width", e => e.words ? 1.5 : (e.type === "components" || e.type === "merge_candidate" || e.type === "same_word") ? 1 : 1.8)
      .attr("stroke-opacity", e => e.type === "same_word" ? (e.words ? 0.45 : 0.65) : 1)
      .attr("stroke-dasharray", dashOf);
    line.filter(e => e.words).append("title").text(e => `Gleiches Wort: ${e.words.join(", ")}`);
    const r = n => n.hub ? 5 : 6 + Math.min(6, degree.get(n.id) || 0);
    const strokeDash = n => (n.status === "parked" || n.status === "rejected" || !n.available) ? "2,2" : null;
    const statements = nodes.filter(n => !n.hub);
    const node = g.append("g").selectAll("g.node").data(statements).join("g").attr("class", "node")
      .attr("data-id", n => n.id)
      .attr("data-zone", n => mode === "chain" && n.triple ? "shared" : "other");
    const arc = d3.arc();
    node.each(function (n) {
      const wedges = wedgesOf(n, mode === "chain" && stripesOn), radius = r(n), step = 2 * Math.PI / wedges.length;
      d3.select(this).selectAll("path").data(wedges).join("path")
        .attr("d", (w, i) => arc({ innerRadius: 0, outerRadius: radius, startAngle: i * step, endAngle: (i + 1) * step }))
        .attr("fill", w => w.fill);
      d3.select(this).append("circle").attr("r", radius).attr("fill", "none")
        .attr("stroke", n.status === "attested" ? "#1a202c" : "#4a5568")
        .attr("stroke-width", n.status === "attested" ? 1.8 : 1.1)
        .attr("stroke-dasharray", strokeDash(n));
    });
    const hub = g.append("g").selectAll("rect").data(hubs).join("rect").attr("class", "hub")
      .attr("width", 10).attr("height", 10).attr("fill", "#b2f5ea")
      .attr("stroke", "#2c7a7b").attr("stroke-width", 1.2);
    const label = g.append("g").selectAll("text").data(nodes).join("text")
      .attr("class", n => n.hub ? "hub-label" : null)
      .text(n => n.hub ? `${n.word} (${n.ids.length})` : n.id).attr("font-size", 9)
      .attr("fill", n => n.hub ? "#2c7a7b" : "#4a5568").attr("dx", n => r(n) + 2).attr("dy", 3);

    const placeIslands = () => {
      // First pack the stored components as circles in two dimensions.
      // A component's group is a soft region, not a fixed vertical line.
      const ordered = [...comps.values()]
        .sort((a, b) => b.nodes.length - a.nodes.length || a.nodes[0].id.localeCompare(b.nodes[0].id));
      const regionIndex = new Map();
      ordered.forEach(c => {
        c.anchorX = sideOf([...c.groups]);
        const key = String(c.anchorX), i = regionIndex.get(key) || 0;
        regionIndex.set(key, i + 1);
        const angle = i * 2.399963, spread = 28 * Math.sqrt(i);
        c.x = c.anchorX + Math.cos(angle) * spread;
        c.y = H / 2 + Math.sin(angle) * spread;
        c.radius = Math.max(18, 17 * Math.sqrt(c.nodes.length));
      });
      const packing = d3.forceSimulation(ordered)
        .force("x", d3.forceX(c => c.anchorX).strength(0.08))
        .force("y", d3.forceY(H / 2).strength(0.035))
        .force("collide", d3.forceCollide(c => c.radius + 10).iterations(2))
        .stop();
      packing.tick(400);
      ordered.forEach(c => {
        c.cx = c.x; c.cy = c.y;
        c.nodes.forEach((n, i) => {
          const angle = i * 2.399963, spread = 18 * Math.sqrt(i);
          n.x = c.cx + Math.cos(angle) * spread;
          n.y = c.cy + Math.sin(angle) * spread;
        });
      });
      hubs.forEach(h => {
        const carriers = h.ids.map(id => byNode.get(id)).filter(Boolean);
        h.x = carriers.reduce((sum, n) => sum + n.x, 0) / carriers.length;
        h.y = carriers.reduce((sum, n) => sum + n.y, 0) / carriers.length;
        h.cx = h.x; h.cy = h.y;
      });
      guides.append("g").selectAll("text").data(groups).join("text").attr("class", "pole-label")
        .attr("x", (gr, i) => poleX(i)).attr("y", 28)
        .attr("text-anchor", (gr, i) => dirOf(poleX(i)) > 0 ? "start" : dirOf(poleX(i)) < 0 ? "end" : "middle")
        .text((gr, i) => `${gr} · ${data.groups[i].seeds.length} Saat · ${nodes.filter(n => n.groups.includes(gr)).length} gezeigt · ${unshown(gr)} ohne Verbindung`);
      // Stored links shape each island. Rare shared words attract weakly;
      // common words divide their pull among all of their carriers.
      const layoutEdges = storedEdges.concat(wordForces, spokes);
      sim = d3.forceSimulation(nodes)
        .force("link", d3.forceLink(layoutEdges).id(n => n.id)
          .distance(e => e.type === "same_word" ? 100 : 55)
          .strength(e => e.type === "same_word" ? (e.weight ? Math.min(0.12, 0.07 * e.weight) : 0.02) : 0.45))
        .force("charge", d3.forceManyBody().strength(n => n.hub ? -45 : -115).distanceMax(220))
        .force("collide", d3.forceCollide().radius(n => r(n) + 6).iterations(2))
        .force("x", d3.forceX(n => n.triple ? tripleX : n.hub ? n.cx : n.comp.cx).strength(n => n.triple ? 0.3 : n.hub ? 0.015 : 0.1))
        .force("y", d3.forceY(n => n.hub ? n.cy : n.comp.cy).strength(n => n.hub ? 0.015 : 0.08))
        .stop();
      sim.tick(550);
    };

    const placeStages = () => {
      // Each stored island gets its own vertical band. Within that band,
      // statements occupy their derivation depth's column. Repeated
      // barycentre sweeps place connected neighbours near one another.
      if (!statements.length) {
        guides.append("text").attr("class", "pole-label").attr("x", W / 2).attr("y", H / 2)
          .attr("text-anchor", "middle").text("Aus dieser Saat folgt keine gezeichnete Verbindung.");
        return;
      }
      const maxDepth = Math.max(0, ...statements.map(n => sub.depth.get(n.id) || 0));
      const stageGap = groups.length === 1
        ? Math.min(150, (W - 240) / Math.max(1, maxDepth))
        : Math.min(145, (W / 2 - 140) / Math.max(1, maxDepth));
      const stageX = (gr, depth) => {
        if (groups.length === 1) return 120 + depth * stageGap;
        const pole = poleX(groups.indexOf(gr));
        return pole + dirOf(pole) * depth * stageGap;
      };
      const regions = new Map();
      [...comps.values()].sort((a, b) => b.nodes.length - a.nodes.length || a.nodes[0].id.localeCompare(b.nodes[0].id)).forEach(c => {
        c.layers = new Map();
        c.nodes.forEach(n => {
          const depth = sub.depth.get(n.id) || 0;
          if (!c.layers.has(depth)) c.layers.set(depth, []);
          c.layers.get(depth).push(n);
        });
        c.bandHeight = Math.max(100, Math.max(...[...c.layers.values()].map(layer => layer.length)) * 42 + 50);
        const key = String(sideOf([...c.groups]));
        if (!regions.has(key)) regions.set(key, []);
        regions.get(key).push(c);
      });
      regions.forEach(components => {
        const total = components.reduce((sum, c) => sum + c.bandHeight, 0) + (components.length - 1) * 26;
        let top = H / 2 - total / 2;
        components.forEach(c => { c.cy = top + c.bandHeight / 2; top += c.bandHeight + 26; });
      });
      const neighbours = new Map(statements.map(n => [n.id, []]));
      storedEdges.filter(e => e.rests_on).forEach(e => {
        neighbours.get(e.source.id).push(e.target);
        neighbours.get(e.target.id).push(e.source);
      });
      comps.forEach(c => {
        c.layers.forEach(layer => layer.sort((a, b) => a.id.localeCompare(b.id)));
        const order = new Map();
        const updateOrder = layer => layer.forEach((n, i) => order.set(n.id, (i + 0.5) / layer.length));
        c.layers.forEach(updateOrder);
        const sweep = (depth, adjacent) => {
          const layer = c.layers.get(depth) || [];
          const score = n => {
            const near = neighbours.get(n.id).filter(m => m.comp === c && (sub.depth.get(m.id) || 0) === adjacent);
            return near.length ? near.reduce((sum, m) => sum + order.get(m.id), 0) / near.length : order.get(n.id);
          };
          layer.sort((a, b) => score(a) - score(b) || a.id.localeCompare(b.id));
          updateOrder(layer);
        };
        for (let pass = 0; pass < 4; pass++) {
          for (let depth = 1; depth <= maxDepth; depth++) sweep(depth, depth - 1);
          for (let depth = maxDepth - 1; depth >= 0; depth--) sweep(depth, depth + 1);
        }
        c.layers.forEach((layer, depth) => layer.forEach((n, i) => {
          const from = n.reached_from.length ? n.reached_from : [...c.groups];
          n.x = from.reduce((sum, gr) => sum + stageX(gr, depth), 0) / from.length;
          n.y = c.cy + (i - (layer.length - 1) / 2) * 42;
        }));
      });
      const top = Math.min(...statements.map(n => n.y)) - 45;
      const bottom = Math.max(...statements.map(n => n.y)) + 35;
      const columns = groups.flatMap(gr => Array.from({ length: maxDepth + 1 }, (_, depth) => ({ gr, depth })));
      guides.selectAll("line").data(columns).join("line")
        .attr("x1", d => stageX(d.gr, d.depth)).attr("x2", d => stageX(d.gr, d.depth))
        .attr("y1", top + 15).attr("y2", bottom).attr("stroke", "#e2e8f0").attr("stroke-dasharray", "4,6");
      guides.selectAll("text").data(columns).join("text").attr("class", "pole-label")
        .attr("x", d => stageX(d.gr, d.depth)).attr("y", top).attr("text-anchor", "middle")
        .text(d => d.depth ? `${d.depth}. Schritt` : `${d.gr} · Saat`);
    };

    if (mode === "chain") placeIslands(); else placeStages();
    const draw = () => {
      line.attr("x1", e => e.source.x).attr("y1", e => e.source.y).attr("x2", e => e.target.x).attr("y2", e => e.target.y);
      node.attr("transform", n => `translate(${n.x},${n.y})`);
      hub.attr("x", n => n.x - 5).attr("y", n => n.y - 5);
      label.attr("x", n => n.x).attr("y", n => n.y);
    };
    draw();
    if (sim) sim.on("tick", draw);
    const drag = d3.drag()
      .on("start", (ev, n) => { n.dragMoved = false; })
      .on("drag", (ev, n) => {
        n.dragMoved = true;
        if (sim) { sim.alphaTarget(0.2).restart(); n.fx = ev.x; n.fy = ev.y; }
        else { n.x = ev.x; n.y = ev.y; draw(); }
      })
      .on("end", (ev, n) => {
        if (!sim || !n.dragMoved) return;
        sim.alphaTarget(0);
        n.fx = null; n.fy = null;
      });
    node.call(drag); hub.call(drag);

    const showTip = (ev, n) => {
      tip.style.display = "block";
      const from = (n.reached_from || []).length ? " · aus " + n.reached_from.map(esc).join(" und ") : "";
      const border = (n.word_linked_to || []).length ? " · über ein Wort an " + n.word_linked_to.map(esc).join(", ") : "";
      tip.innerHTML = `<b>${esc(n.id)}</b> · ${esc(n.status || "kein Datensatz")}${n.groups.length ? " · Saat " + n.groups.map(esc).join(", ") : ""}${from}${border}<br>${esc(n.text)}`;
      const p = document.getElementById("graph").getBoundingClientRect();
      tip.style.left = (ev.clientX - p.left + 14) + "px"; tip.style.top = (ev.clientY - p.top + 14) + "px";
    };
    node.on("mousemove", showTip).on("mouseleave", () => { tip.style.display = "none"; });
    let focusedId = null, focusStep = 0;
    const neighbours = new Map(statements.map(n => [n.id, new Set()]));
    const joinNeighbours = (a, b) => {
      if (!neighbours.has(a) || !neighbours.has(b)) return;
      neighbours.get(a).add(b); neighbours.get(b).add(a);
    };
    storedEdges.forEach(e => joinNeighbours(e.source.id, e.target.id));
    wordForces.forEach(e => joinNeighbours(e.source.id, e.target.id));
    const distancesFrom = start => {
      const distance = new Map([[start, 0]]), queue = [start];
      for (const id of queue) for (const next of neighbours.get(id) || []) {
        if (!distance.has(next)) { distance.set(next, distance.get(id) + 1); queue.push(next); }
      }
      return distance;
    };
    hub.on("mousemove", (ev, h) => { tip.style.display = "block"; tip.innerHTML = `<b>${esc(h.word)}</b> · gleiches Wort in ${h.ids.length} Aussagen: ${h.ids.map(esc).join(", ")}`; const p = document.getElementById("graph").getBoundingClientRect(); tip.style.left = (ev.clientX - p.left + 14) + "px"; tip.style.top = (ev.clientY - p.top + 14) + "px"; })
      .on("mouseleave", () => { tip.style.display = "none"; })
      .on("click", (ev, h) => {
        ev.stopPropagation();
        focusedId = null; focusStep = 0;
        const carriers = new Set(h.ids);
        node.classed("dim", m => !carriers.has(m.id)).classed("origin", false).classed("frontier", false);
        hub.classed("dim", m => m.id !== h.id);
        label.classed("dim", m => m.hub ? m.id !== h.id : !carriers.has(m.id));
        line.classed("dim", e => !(e.type === "same_word" && e.source.id === h.id)).classed("active-edge", false);
        let html = `<h2>Wort</h2><div class="text">${esc(h.word)}</div><div class="hint">Steht in mehreren Aussagen des Netzes. Keine gespeicherte Verbindung.</div>`;
        h.ids.forEach(id => { const m = byNode.get(id); if (m) html += `<div class="lk"><a data-id="${esc(id)}">${esc(id)}</a> · ${esc(m.status || "")} · ${esc(m.text || "")}</div>`; });
        panel.innerHTML = html;
        panel.querySelectorAll("a[data-id]").forEach(a => a.addEventListener("click", () => { const m = byNode.get(a.dataset.id); if (m) focus(m); }));
      });
    const focus = (n) => {
      const distance = distancesFrom(n.id), maxStep = Math.max(...distance.values());
      focusStep = focusedId === n.id ? (focusStep >= maxStep ? 0 : focusStep + 1) : 0;
      focusedId = n.id;
      const selectedIds = new Set([...distance].filter(([, d]) => focusStep === 0 || d <= focusStep).map(([id]) => id));
      const activeHubs = new Set(hubs.filter(h => h.ids.filter(id => selectedIds.has(id)).length >= 2).map(h => h.id));
      const selected = m => selectedIds.has(m.id);
      const edgeActive = e => e.source.hub
        ? activeHubs.has(e.source.id) && selected(e.target)
        : selected(e.source) && selected(e.target);
      node.classed("dim", m => !selected(m))
        .classed("origin", m => m.id === n.id)
        .classed("frontier", m => focusStep > 0 && m.id !== n.id && distance.get(m.id) === focusStep);
      hub.classed("dim", m => !activeHubs.has(m.id));
      label.classed("dim", m => m.hub ? !activeHubs.has(m.id) : !selected(m));
      line.classed("dim", e => !edgeActive(e)).classed("active-edge", edgeActive);
      const grouped = new Map();
      n.links.forEach(l => { if (!grouped.has(l.phrase)) grouped.set(l.phrase, []); grouped.get(l.phrase).push(l); });
      let h = `<h2>Aussage</h2><div class="id">${esc(n.id)} · ${esc(n.status || "kein Datensatz")}${n.kind ? " · " + esc(n.kind) : ""}${n.groups.length ? " · Saat: " + n.groups.map(esc).join(", ") : " · nur über die Kette"}</div>`;
      const nextStep = focusStep >= maxStep ? "ganzer Bereich" : `${focusStep + 1} Schritt${focusStep + 1 === 1 ? "" : "e"}`;
      h += `<div class="hint focus-state">${focusStep ? `Bis ${focusStep} Schritt${focusStep === 1 ? "" : "e"}: ${selectedIds.size}` : `Ganzer verbundener Bereich: ${selectedIds.size}`} Aussagen hervorgehoben · nächster Klick: ${nextStep}</div>`;
      h += `<div class="hint">über gespeicherte Verbindungen erreichbar aus: ${(n.reached_from || []).map(esc).join(", ") || "keiner Saat"}${(n.word_linked_to || []).length ? " · nur über ein gleiches Wort angrenzend an: " + n.word_linked_to.map(esc).join(", ") : ""}</div>`;
      h += `<div class="text">${esc(n.text) || "<i>kein Datensatz</i>"}</div>`;
      if (!grouped.size) h += `<div class="hint">keine gespeicherten Verbindungen</div>`;
      grouped.forEach((ls, phrase) => {
        h += `<div class="phrase">${esc(phrase)}</div>`;
        ls.forEach(l => { h += `<div class="lk"><a data-id="${esc(l.id)}">${esc(l.id)}</a> · ${esc(l.status || "kein Datensatz")} · ${esc(l.text || "")}</div>`; });
      });
      h += `<div class="hint" style="margin-top:10px">Kette: ${n.chain_others} weitere Aussagen hängen mit ${esc(n.id)} zusammen, bis ${n.chain_reach} Schritte weit.</div>`;
      panel.innerHTML = h;
      panel.querySelectorAll("a[data-id]").forEach(a => a.addEventListener("click", () => { const m = byNode.get(a.dataset.id); if (m) focus(m); }));
    };
    node.on("click", (ev, n) => { ev.stopPropagation(); focus(n); });
    svg.on("click", () => { focusedId = null; focusStep = 0; node.classed("dim", false).classed("origin", false).classed("frontier", false); hub.classed("dim", false); label.classed("dim", false); line.classed("dim", false).classed("active-edge", false); });
    fit();
  }

  document.getElementById("mode-chain").addEventListener("click", () => build("chain"));
  document.getElementById("mode-tree").addEventListener("click", () => build("tree"));
  window.addEventListener("resize", () => build(currentMode));
  build(params.get("mode") === "tree" ? "tree" : "chain");
})();
</script>
</body></html>
"""
