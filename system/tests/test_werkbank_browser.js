// Pure controller tests: no browser, network or production store.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../werkbank/pages.py'), 'utf8');
const script = source.split('SCRIPT = """\n<script>')[1].split('</script>')[0];
const tick = () => new Promise(resolve => setImmediate(resolve));

function setup(options = {}) {
  const requests = [], navigations = [], events = {}, noteEvents = {};
  const mark = {checked: false};
  const altMark = {checked: false};
  // A detached alternative stands alone: one box, no vormerken (lists.py "detached").
  const formulations = options.detached ? [
    {dataset: {label: 'draft-alt1', wording: '1'}, querySelector: () => null},
  ] : [
    {dataset: {label: 'draft', wording: '2'}, querySelector: () => mark},
    {dataset: {label: 'draft-alt1', wording: '1'}, querySelector: () => altMark},
  ];
  const note = {value: '', addEventListener: (name, callback) => { noteEvents[name] = callback; }};
  const saved = {textContent: '', classList: {toggle() {}}};
  const status = {textContent: ''};
  const article = {
    id: 'draft',
    dataset: options.detached ? {wording: '1', detached: ''} : {wording: '2'},
    addEventListener(name, callback) { events[name] = callback; },
    querySelector(selector) {
      return selector === 'textarea.note' ? note : selector === '.saved' ? saved : mark;
    },
    querySelectorAll(selector) { return selector === '.formulation' ? formulations : []; },
  };
  const link = {href: '/kontrolle/test.md', addEventListener(name, callback) { this[name] = callback; }};
  const document = {
    body: {dataset: {list: 'test.md', owner: 'mz'}},
    querySelectorAll(selector) {
      if (selector === 'article[data-open]') return [article];
      if (selector === 'a[data-review]') return [link];
      return [];
    },
    querySelector(selector) {
      return selector === '.review-save-status' ? status : {classList: {toggle() {}}};
    },
  };
  vm.runInNewContext(script, {
    document,
    window: {location: {assign: url => navigations.push(url)}},
    fetch: (url, options) => new Promise((resolve, reject) => requests.push({
      url, body: JSON.parse(options.body), resolve, reject,
    })),
    setTimeout: () => 1,
    clearTimeout() {},
  });
  return {
    requests, navigations, mark, altMark, note, status,
    change() { events.change({target: {matches: () => true}}); },
    type() { noteEvents.input(); },
    review() { link.click({preventDefault() {}}); },
    respond(index, ok = true) {
      requests[index].resolve({ok, json: () => Promise.resolve(ok ? [{at: '2026-09-26T10:00:00Z'}] : {error: 'save failed'})});
    },
  };
}

test('rapid selections persist in order; review waits for the last acknowledgement', async () => {
  const ui = setup();
  ui.mark.checked = true;
  ui.change();
  ui.mark.checked = false;
  ui.change();
  ui.review();
  await tick();
  assert.equal(ui.requests.length, 1);
  assert.equal(ui.requests[0].body[0].enter, true);
  assert.equal(ui.requests[0].body[0].wording, 2, 'an answer names the Fassung the page showed');
  assert.deepEqual(ui.requests[0].body.map(a => a.label), ['draft', 'draft-alt1'],
    'one request carries an answer for every formulation of the block');
  assert.equal(ui.requests[0].body[1].enter, false, 'each formulation its own vormerken');
  assert.deepEqual(ui.requests[0].body[1].belege, ui.requests[0].body[0].belege);
  assert.equal(ui.requests[0].body[1].wording, 1);
  assert.deepEqual(ui.navigations, []);
  ui.respond(0);
  await tick();
  assert.equal(ui.requests.length, 2);
  assert.equal(ui.requests[1].body[0].enter, false);
  assert.deepEqual(ui.navigations, []);
  ui.respond(1);
  await tick();
  assert.deepEqual(ui.navigations, ['/kontrolle/test.md']);
});

test('review flushes a note even before its autosave timer fires', async () => {
  const ui = setup();
  ui.note.value = 'An exact research instruction.';
  ui.type();
  ui.review();
  await tick();
  assert.equal(ui.requests[0].body[0].note, ui.note.value);
  assert.equal(ui.requests[0].body[1].note, ui.note.value, "the note is the block's");
  assert.deepEqual(ui.navigations, []);
  ui.respond(0);
  await tick();
  assert.deepEqual(ui.navigations, ['/kontrolle/test.md']);
});

test('a failed save keeps review closed; a successful correction permits it', async () => {
  const ui = setup();
  ui.change();
  ui.review();
  await tick();
  ui.respond(0, false);
  await tick();
  assert.deepEqual(ui.navigations, []);
  assert.match(ui.status.textContent, /nicht gespeichert/);
  ui.change();
  ui.review();
  await tick();
  ui.respond(1);
  await tick();
  assert.deepEqual(ui.navigations, ['/kontrolle/test.md']);
});

// --- /neu: the page script of werkbank/entry_page.py ------------------------

const entrySource = fs.readFileSync(path.join(__dirname, '../werkbank/entry_page.py'), 'utf8');
const entryScript = entrySource.split('ENTRY_SCRIPT = """\n<script>')[1].split('</script>')[0];

function element(tag) {
  const el = {
    tagName: tag, children: [], value: '', hidden: false, disabled: false, readOnly: false,
    className: '', dataset: {}, listeners: {}, open: false, _text: '',
    appendChild(child) { this.children.push(child); return child; },
    addEventListener(name, callback) { this.listeners[name] = callback; },
  };
  Object.defineProperty(el, 'textContent', {
    get() { return this._text + this.children.map(child => child.textContent).join(''); },
    set(value) { this._text = String(value); this.children = []; },
  });
  return el;
}

function b64url(value) {
  return Buffer.from(JSON.stringify(value), 'utf8').toString('base64')
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

const RECORD = {
  text: 'Übergroße Kürbisse suchen Wärme im Beet.',
  text_lang: 'de',
  belege: [{doc_id: 'zot_demo_000000', text_start: 10, text_end: 40, quote: 'eine Stelle „mit“ Umlauten: äöü'}],
  origin: 'Beleg-Viewer, 2026-09-27',
};
const CHECKED = {
  ok: true, blocked: false, problems: [], similar: [{id: 'S-1', status: 'attested', text: 'Ähnlich.', mark: 'near', note: 'gemeinsame Wörter: beet'}],
  belege: [{verified: true, work: 'Example (2020). Titel', pages: 'S. 633', quote: 'eine Stelle „mit“ Umlauten: äöü',
            context: {pre: 'davor', post: 'danach', problem: ''}, locator: 'doc x · 10–40', viewer_link: 'http://127.0.0.1:8791/viewer/x#stelle=10:40', problems: []}],
};

function entryPage(hash) {
  const ids = {};
  for (const id of ['fehler', 'aussage', 'text', 'sprache', 'herkunft', 'belege', 'aehnliche', 'stand', 'pruefen', 'ergebnis']) {
    ids[id] = element(id === 'text' ? 'textarea' : 'div');
  }
  ids.fehler.hidden = true; ids.aussage.hidden = true; ids.sprache.value = 'de';
  const buttons = ['warteraum', 'attested', 'proposed'].map(ziel => {
    const button = element('button'); button.dataset.ziel = ziel; button.disabled = true; return button;
  });
  const requests = [];
  const document = {
    getElementById: id => ids[id],
    createElement: tag => element(tag),
    createTextNode: text => ({textContent: text}),
    querySelectorAll: selector => (selector === 'button[data-ziel]' ? buttons : []),
  };
  const reloads = [], windowEvents = {};
  const window = {
    location: {hash, reload: () => reloads.push(true)},
    crypto: {randomUUID: () => 'sitzung-test-0001'},
    addEventListener: (name, callback) => { windowEvents[name] = callback; },
  };
  vm.runInNewContext(entryScript, {
    document, window, atob, TextDecoder,
    fetch: (url, options) => new Promise((resolve, reject) => requests.push({
      url, body: JSON.parse(options.body), headers: options.headers, resolve, reject,
    })),
  });
  return {
    ids, buttons, requests, window, reloads, windowEvents,
    respond(index, body, ok = true) {
      requests[index].resolve({ok, json: () => Promise.resolve(body)});
    },
    click(ziel) { buttons.find(b => b.dataset.ziel === ziel).listeners.click(); },
    open() { return buttons.map(b => !b.disabled); },
  };
}

test('/neu decodes the base64url UTF-8 record, shows it and asks for the check', async () => {
  const page = entryPage('#record=' + b64url(RECORD));
  assert.equal(page.ids.text.value, RECORD.text);
  assert.equal(page.ids.sprache.value, 'de');
  assert.equal(page.ids.herkunft.textContent, RECORD.origin);
  assert.equal(page.ids.aussage.hidden, false);
  assert.match(page.ids.belege.textContent, /noch nicht geprüft/);
  assert.equal(page.requests.length, 1);
  assert.equal(page.requests[0].url, '/api/neu/pruefen');
  assert.equal(page.requests[0].headers['X-Werkbank'], '1');
  assert.deepEqual(page.requests[0].body, {record: RECORD});
  assert.deepEqual(page.open(), [false, false, false]);
});

test('/neu opens the three destinations after a passing check; one click is one request', async () => {
  const page = entryPage('#record=' + b64url(RECORD));
  page.respond(0, CHECKED);
  await tick(); await tick();
  assert.deepEqual(page.open(), [true, true, true]);
  assert.match(page.ids.belege.textContent, /Zitat an dieser Stelle von cite\(\) bestätigt/);
  assert.match(page.ids.aehnliche.textContent, /S-1/);
  page.click('attested');
  page.click('attested');
  page.click('proposed');
  await tick();
  assert.equal(page.requests.length, 2);
  assert.equal(page.requests[1].url, '/api/neu/eintragen');
  assert.deepEqual(page.requests[1].body, {record: RECORD, ziel: 'attested', sitzung: 'sitzung-test-0001'});
  assert.deepEqual(page.open(), [false, false, false]);
  page.respond(1, {ok: true, ziel: 'attested', id: 'S-900', status: 'attested', wiederholt: false,
    statement: {id: 'S-900', status: 'attested', text: RECORD.text, belege: [{work: 'Example (2020). Titel', printed_pages: ['633']}]}});
  await tick(); await tick();
  assert.match(page.ids.ergebnis.textContent, /S-900 · attested/);
  assert.deepEqual(page.open(), [false, false, false]);
  page.click('warteraum');
  await tick();
  assert.equal(page.requests.length, 2);
});

test('/neu keeps entry closed when a Beleg fails its check, and says why', async () => {
  const page = entryPage('#record=' + b64url(RECORD));
  page.respond(0, {ok: false, blocked: true, similar: [], problems: ['Beleg 1 ist nicht bestätigt: not found'],
    belege: [Object.assign({}, CHECKED.belege[0], {verified: false, reason: 'not found'})]});
  await tick(); await tick();
  assert.deepEqual(page.open(), [false, false, false]);
  assert.equal(page.ids.fehler.hidden, false);
  assert.match(page.ids.fehler.textContent, /Beleg 1 ist nicht bestätigt/);
  assert.match(page.ids.belege.textContent, /NICHT bestätigt/);
});

test('/neu closes entry when the sentence changes after the check, until it is checked again', async () => {
  const page = entryPage('#record=' + b64url(RECORD));
  page.respond(0, CHECKED);
  await tick(); await tick();
  page.ids.text.value = RECORD.text + ' Berichtigt.';
  page.ids.text.listeners.input();
  assert.deepEqual(page.open(), [false, false, false]);
  assert.match(page.ids.stand.textContent, /erneut prüfen/);
  page.ids.pruefen.listeners.click();
  assert.equal(page.requests[1].body.record.text, RECORD.text + ' Berichtigt.');
  page.respond(1, CHECKED);
  await tick(); await tick();
  assert.deepEqual(page.open(), [true, true, true]);
});

test('/neu says so when the fragment cannot be read, and asks nothing', () => {
  const page = entryPage('#record=%%%');
  assert.equal(page.requests.length, 0);
  assert.equal(page.ids.fehler.hidden, false);
  assert.match(page.ids.fehler.textContent, /lässt sich nicht lesen/);
  const empty = entryPage('');
  assert.equal(empty.requests.length, 0);
  assert.match(empty.ids.fehler.textContent, /Kein Datensatz/);
});

test('/neu loads itself again when a new record arrives in the same tab', () => {
  const page = entryPage('#record=' + b64url(RECORD));
  assert.deepEqual(page.reloads, []);
  page.windowEvents.hashchange();
  assert.deepEqual(page.reloads, [true]);
});

// --- the Kontrollblick's Eintragen: REVIEW_SCRIPT of werkbank/pages.py -------------

const reviewScript = source.split('REVIEW_SCRIPT = """\n<script>')[1].split('</script>')[0];

function reviewPage() {
  const button = element('button');
  const box = element('div');
  box.dataset = {list: 'kapitel32.md', stand: '{"answers": 1, "entered": 0, "revision": 0, "wordings": 1}',
                 auswahl: '[{"label": "M23", "wording": 2}]'};
  box.querySelector = () => button;
  const where = element('div');
  const requests = [];
  const document = {
    querySelector: selector => (selector === '.eintragen' ? box : null),
    getElementById: () => where,
    createElement: tag => element(tag),
  };
  const window = {crypto: {randomUUID: () => 'sitzung-test-0002'}, location: {pathname: '/kontrolle/kapitel32.md', search: '?belege=alle'}};
  vm.runInNewContext(reviewScript, {
    document, window, JSON,
    fetch: (url, options) => new Promise(resolve => requests.push({url, body: JSON.parse(options.body), resolve})),
  });
  return {
    button, where, requests,
    click() { button.listeners.click(); },
    respond(index, ok, body) { requests[index].resolve({ok, json: () => Promise.resolve(body)}); },
  };
}

test('Eintragen posts the state and selection the page showed, once', async () => {
  const page = reviewPage();
  page.click();
  page.click();
  assert.equal(page.requests.length, 1);
  assert.equal(page.requests[0].url, '/api/eintragen/kapitel32.md');
  assert.deepEqual(page.requests[0].body, {
    stand: {answers: 1, entered: 0, revision: 0, wordings: 1},
    auswahl: [{label: 'M23', wording: 2}], sitzung: 'sitzung-test-0002',
  });
  page.respond(0, true, {ok: true, liste: 'kapitel32.md', commit: 'abc123', liste_verschoben: null,
    wiederholt: false, eingetragen: [{label: 'M23', wording: 2, id: 'S-900',
      statement: {status: 'attested', text: 'Neuer Satz.', belege: [{work: 'Example (2020)', printed_pages: ['633']}]}}]});
  await tick(); await tick();
  assert.match(page.where.textContent, /Eingetragen, als deine Aussagen/);
  assert.match(page.where.textContent, /S-900 · attested · M23 \(Fassung 2\)/);
  assert.match(page.where.textContent, /Dolt-Commit abc123/);
  assert.equal(page.button.disabled, true);
});

test('a refused Eintragen says what changed and offers to load the page again', async () => {
  const page = reviewPage();
  page.click();
  page.respond(0, false, {ok: false, error: 'Seit die Seite angezeigt wurde, hat sich die Liste geändert; nichts eingetragen.',
    problems: ['Neue Fassung bei M23']});
  await tick(); await tick();
  assert.match(page.where.textContent, /nichts eingetragen/);
  assert.match(page.where.textContent, /Neue Fassung bei M23/);
  assert.match(page.where.textContent, /Kontrollblick neu laden/);
  assert.equal(page.button.disabled, true);
});

// --- the list page's block of formulations: BLOCK_SCRIPT of werkbank/pages.py ----

const blockScript = source.split('BLOCK_SCRIPT = """\n<script>')[1].split('</script>')[0];

function el(tag) {
  const e = element(tag);
  e.style = {};
  e.scrollHeight = 40;
  e.focus = function (options) { this.focusedWith = options || {}; };
  e.setSelectionRange = function (start, end) { this.selection = [start, end]; };
  e.removeAttribute = function (name) { delete this[name]; };
  const plain = e.appendChild;
  e.appendChild = function (child) {
    // As in a real DOM, appending moves a node away from its former parent.
    if (child.parentNode && child.parentNode.children) {
      child.parentNode.children = child.parentNode.children.filter(c => c !== child);
    }
    child.parentNode = this;
    return plain.call(this, child);
  };
  const matches = (child, selector) => {
    const [tag, cls] = selector.includes('.') ? selector.split('.') : [selector, null];
    if (cls) return String(child.className).split(' ').includes(cls) && (!tag || child.tagName === tag);
    return child.tagName === tag;
  };
  e.querySelector = function (selector) {
    const walk = node => {
      for (const child of node.children || []) {
        if (matches(child, selector)) return child;
        const found = walk(child);
        if (found) return found;
      }
      return null;
    };
    return walk(this);
  };
  e.querySelectorAll = function (selector) {
    const out = [];
    const walk = node => {
      for (const child of node.children || []) {
        if (matches(child, selector)) out.push(child);
        walk(child);
      }
    };
    walk(this);
    return out;
  };
  return e;
}

function formulation(label, wording, text) {
  const f = el('div');
  f.className = 'formulation';
  f.dataset = {label, wording: String(wording), lang: 'de'};
  const field = el('textarea'); field.className = 'statement sentence-edit';
  field.value = text; field.dataset = {saved: text};
  const state = el('div'); state.className = 'fassung-state';
  const conflict = el('div'); conflict.className = 'fassung-conflict'; conflict.hidden = true;
  const fold = el('details'); fold.className = 'fassungen'; fold.hidden = true;
  const summary = el('summary'); const ol = el('ol');
  fold.appendChild(summary); fold.appendChild(ol);
  [field, state, conflict, fold].forEach(child => f.appendChild(child));
  return {f, field, state, conflict, fold, ol, summary};
}

function blockPage(flushed = true) {
  const original = formulation('M23', 1, 'Der Originalsatz.');
  const alternative = formulation('M23-alt1', 1, 'Die Alternative.');
  const article = el('article');
  article.id = 'M23';
  const list = el('div'); list.className = 'formulations';
  list.appendChild(original.f); list.appendChild(alternative.f);
  const fresh = el('div'); fresh.className = 'new-formulations';
  const plus = el('button'); plus.className = 'add-formulation';
  const button = el('button'); button.className = 'save-fassungen'; button.disabled = true;
  const blockState = el('span'); blockState.className = 'block-state';
  const tally = el('span'); tally.className = 'status f-count'; tally.textContent = '2 Formulierungen';
  [tally, list, fresh, plus, button, blockState].forEach(child => article.appendChild(child));
  const requests = [], replaced = [], windowEvents = {};
  const navLink = {textContent: 'M23 +1'};
  let flushes = 0;
  const win = {
    location: {pathname: '/liste/kapitel32.md', search: '', replace: url => replaced.push(url),
               reload: () => replaced.push('reload'), assign: url => replaced.push(url)},
    werkbankFlush: () => { flushes += 1; return Promise.resolve(flushed); },
    addEventListener: (name, callback) => { windowEvents[name] = callback; },
  };
  vm.runInNewContext(blockScript, {
    window: win,
    document: {
      body: {dataset: {list: 'kapitel32.md', owner: 'mz'}},
      createElement: tag => el(tag),
      querySelectorAll: selector => (selector === 'article[data-open]' ? [article]
        : selector === 'textarea.sentence-edit' ? article.querySelectorAll('textarea') : []),
      querySelector: selector => (selector === 'nav a[href="#M23"]' ? navLink : null),
    },
    fetch: (url, options) => new Promise(resolve => requests.push({url, body: JSON.parse(options.body), resolve})),
  });
  return {
    original, alternative, fresh, list, tally, navLink, windowEvents, win,
    button, blockState, requests, replaced, flushes: () => flushes,
    type(box, text) { box.field.value = text; box.field.listeners.input(); },
    plus() { plus.listeners.click(); },
    save() { button.listeners.click(); },
    newField(n = 0) { return page_new(fresh, n); },
    respond(index, status, body) { requests[index].resolve({status, json: () => Promise.resolve(body)}); },
  };
}

function page_new(fresh, n) {
  return fresh.children[n].children.find(child => child.tagName === 'textarea');
}

const settle = async () => { for (let i = 0; i < 8; i += 1) await tick(); };

test('"Fassungen speichern" saves only the changed boxes, each as its own draft', async () => {
  const page = blockPage();
  assert.equal(page.button.disabled, true);
  page.type(page.alternative, ' Die Alternative, neu gefasst. ');
  assert.equal(page.button.disabled, false);
  page.save();
  await settle();
  assert.equal(page.requests.length, 1);
  assert.equal(page.requests[0].url, '/api/fassung/kapitel32.md');
  assert.deepEqual(page.requests[0].body,
    {label: 'M23-alt1', based_on: 1, text: 'Die Alternative, neu gefasst.', text_lang: 'de'});
  page.respond(0, 200, {state: 'written',
    previous: {wording: 1, text: 'Die Alternative.', by: 'mz', where: 'werkbank', at: '2026-09-30T13:40:21Z'},
    current: {wording: 2, text: 'Die Alternative, neu gefasst.', by: 'mz', where: 'werkbank', at: '2026-09-30T13:41:00Z'}});
  await settle();
  assert.equal(page.alternative.f.dataset.wording, '2');
  assert.equal(page.alternative.fold.hidden, false);
  assert.equal(page.alternative.ol.children.length, 1);
  assert.equal(page.original.f.dataset.wording, '1', 'the original is untouched');
  assert.equal(page.button.disabled, true);
});

test('"+" opens a box inside the block; saving makes an alternative after the pending saves', async () => {
  const page = blockPage();
  page.plus();
  const field = page.newField();
  assert.equal(field.value, 'Der Originalsatz.');
  assert.equal(page.button.disabled, true, 'an unchanged copy is no alternative');
  assert.equal(field.focusedWith && field.focusedWith.preventScroll, true, 'the cursor goes into the new box, nothing scrolls');
  assert.deepEqual(field.selection, [17, 17], 'at the end of its text');
  // The lines a saved alternative has stand there from the start, as stand-ins.
  const head = field.parentNode.querySelector('.formulation-head');
  assert.match(head.textContent, /neue Formulierung.*Alternative, von dir an der Werkbank, wird beim Speichern angelegt.*vormerken/);
  assert.equal(head.querySelector('input').disabled, true, 'vormerken waits for the save');
  assert.equal(head.querySelector('input').dataset.mark, undefined);
  assert.match(field.parentNode.querySelector('.alt-state').textContent, /Fassung 1 · noch nicht gespeichert/);
  assert.equal(field.parentNode.children.indexOf(head), 0);
  assert.equal(field.parentNode.children.indexOf(field), 1);
  field.value = 'Eine dritte Formulierung.'; field.listeners.input();
  assert.equal(page.button.disabled, false);
  const namedWhenMoved = [];
  const shelve = page.list.appendChild;
  page.list.appendChild = function (child) { namedWhenMoved.push(child.className); return shelve.call(this, child); };
  page.save();
  await settle();
  assert.equal(page.flushes(), 1);
  assert.equal(page.requests[0].url, '/api/alternative/kapitel32.md');
  assert.deepEqual(page.requests[0].body,
    {of: 'M23', based_on: 1, text: 'Eine dritte Formulierung.', text_lang: 'de'});
  page.respond(0, 200, {state: 'written', label: 'M23-alt2', record: {
    label: 'M23-alt2', text: 'Eine dritte Formulierung.', text_lang: 'de',
    alternative_of: {label: 'M23', wording: 1, at: '2026-09-30T16:45:08Z'}}});
  await settle();
  assert.deepEqual(page.replaced, [], 'no reload, no jump');
  const box = field.parentNode;
  assert.equal(box.className, 'formulation', 'the new box became the alternative\'s box');
  assert.deepEqual(namedWhenMoved, ['formulation-new'],
    'moved first, named after: it never stands without its separator line');
  assert.equal(box.dataset.label, 'M23-alt2');
  assert.equal(box.dataset.wording, '1');
  assert.equal(page.list.children[page.list.children.length - 1], box,
    'it stands at the end of the formulations, where the new box was');
  assert.equal(box.querySelector('.formulation-head'), head, 'the same head, filled in: the field below it stays');
  assert.equal(box.children.indexOf(head), 0);
  assert.equal(box.children.indexOf(field), 1);
  assert.match(head.textContent, /M23-alt2.*Alternative, von dir an der Werkbank, 2026-09-30 16:45:08 UTC.*vormerken/);
  const tick = box.querySelector('input');
  assert.equal(tick.type, 'checkbox');
  assert.equal(tick.disabled, false);
  assert.equal(tick.dataset.mark, 'enter', 'its own vormerken');
  assert.match(box.querySelector('.fassung-state').textContent, /Fassung 1 · von dir · an der Werkbank/);
  assert.equal(field.dataset.saved, 'Eine dritte Formulierung.');
  assert.equal(page.tally.textContent, '3 Formulierungen');
  assert.equal(page.navLink.textContent, 'M23 +2');
  assert.match(page.blockState.textContent, /Angelegt: M23-alt2/);
  assert.equal(page.button.disabled, true);
});

test('an unexpected answer to a new alternative offers a reload and does not reload', async () => {
  const page = blockPage();
  page.plus();
  const field = page.newField();
  field.value = 'Noch eine.'; field.listeners.input();
  page.save();
  await settle();
  page.respond(0, 200, {state: 'written', label: 'M23-alt2'});
  await settle();
  assert.deepEqual(page.replaced, []);
  assert.match(page.blockState.textContent, /Seite neu laden/);
});

test('every sentence box grows to its whole text, on load, while typing and after a save', async () => {
  const page = blockPage();
  assert.equal(page.original.field.style.height, '42px', 'fitted on load');
  page.original.field.scrollHeight = 130;
  page.type(page.original, 'Ein langer Satz über vier Zeilen.');
  assert.equal(page.original.field.style.height, '132px', 'fitted while typing');
  page.plus();
  const field = page.newField();
  assert.equal(field.style.height, '42px', 'a new box is fitted too');
  page.alternative.field.scrollHeight = 90;
  page.windowEvents.resize();
  assert.equal(page.alternative.field.style.height, '92px', 'and again when the window changes');
});

test('fitting a box puts the page and the side box back where they were', async () => {
  const page = blockPage();
  // As in a browser: while the box is measured it is short, and a page or
  // side box scrolled to its end is pulled up.
  const side = {scrollTop: 300};
  const field = page.original.field;
  field.closest = selector => (selector === '.sentences' ? side : null);
  page.win.scrollX = 0; page.win.scrollY = 600;
  page.win.scrollTo = (x, y) => { page.win.scrollY = y; };
  let height = '';
  field.style = {
    get height() { return height; },
    set height(value) {
      height = value;
      if (value === 'auto') { side.scrollTop = 190; page.win.scrollY = 450; }
    },
  };
  field.scrollHeight = 176;
  page.type(page.original, 'Ein langer Satz, der wächst.');
  assert.equal(field.style.height, '178px');
  assert.equal(side.scrollTop, 300, 'the side box keeps its place');
  assert.equal(page.win.scrollY, 600, 'the page keeps its place');
});

test('the line with "Fassungen speichern" never gets shorter while a message changes', async () => {
  const page = blockPage();
  const bar = page.button.parentNode;
  bar.offsetHeight = 44;
  page.type(page.original, 'Der Originalsatz, neu.');
  page.save();
  assert.equal(bar.style.minHeight, '44px', 'the room of a two-line message stays');
  await settle();
  page.respond(0, 200, {state: 'written', current: {wording: 2, text: 'Der Originalsatz, neu.', by: 'mz'}});
  await settle();
  bar.offsetHeight = 30;
  page.type(page.original, 'Der Originalsatz, noch einmal neu.');
  page.save();
  assert.equal(bar.style.minHeight, '44px', 'and is not given back');
});

test('a changed original and a new box: the Fassung first, the alternative on it', async () => {
  const page = blockPage();
  page.type(page.original, 'Der Originalsatz, neu.');
  page.plus();
  const field = page.newField();
  field.value = 'Noch eine Formulierung.'; field.listeners.input();
  page.save();
  await settle();
  assert.equal(page.requests[0].url, '/api/fassung/kapitel32.md');
  page.respond(0, 200, {state: 'written', previous: {wording: 1, text: 'Der Originalsatz.', by: 'agent'},
    current: {wording: 2, text: 'Der Originalsatz, neu.', by: 'mz', where: 'werkbank'}});
  await settle();
  assert.equal(page.requests[1].url, '/api/alternative/kapitel32.md');
  assert.equal(page.requests[1].body.based_on, 2);
});

test('a stale "+" shows the newer Fassung and builds on it at the next save', async () => {
  const page = blockPage();
  page.plus();
  const field = page.newField();
  field.value = 'Aus einem alten Tab.'; field.listeners.input();
  page.save();
  await settle();
  page.respond(0, 409, {state: 'conflict', current: {wording: 3, text: 'Neuere Fassung.'}});
  await settle();
  assert.match(page.fresh.children[0].querySelector('.alt-state').textContent, /Inzwischen gibt es Fassung 3/);
  assert.deepEqual(page.replaced, []);
  assert.equal(page.button.disabled, false);
  page.save();
  await settle();
  assert.equal(page.requests[1].body.based_on, 3);
});

test('a refused box shows the newer Fassung, keeps its text, and builds on it when asked', async () => {
  const page = blockPage();
  page.type(page.original, 'Mein Satz aus dem zweiten Tab.');
  page.save();
  await settle();
  page.respond(0, 409, {state: 'conflict', current: {wording: 2, text: 'Neuer Satz.', by: 'mz', where: 'werkbank'}});
  await settle();
  assert.equal(page.original.conflict.hidden, false);
  assert.match(page.original.conflict.textContent, /neuere Fassung, Fassung 2/);
  assert.equal(page.original.field.value, 'Mein Satz aus dem zweiten Tab.');
  const take = page.original.conflict.children.find(child => child.tagName === 'button');
  take.listeners.click();
  page.save();
  await settle();
  assert.equal(page.requests[1].body.based_on, 2);
});

test('no alternative is made while a mark or note is not saved', async () => {
  const page = blockPage(false);
  page.plus();
  const field = page.newField();
  field.value = 'Eine weitere Formulierung.'; field.listeners.input();
  page.save();
  await settle();
  assert.equal(page.requests.length, 0);
  assert.match(page.blockState.textContent, /nicht gespeichert/);
});

test('a detached formulation answers with its own note, detached and without marks', async () => {
  const ui = setup({detached: true});
  ui.note.value = 'Pasted passage, p. 12.';
  ui.type();
  ui.review();
  await tick();
  assert.deepEqual(ui.requests[0].body, [{
    label: 'draft-alt1', enter: false, belege: [], similar: [],
    note: 'Pasted passage, p. 12.', wording: 1, detached: true,
  }]);
});
