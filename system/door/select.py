"""select — Owner describes a set; the door draws it and serves it.

Which act this realizes: Select (L4).  Owner describes a set — a topic, the
skipped ones, the latest ingestion, a whole file, a handful of ids — and the
door draws that set from the store's proposed statements, fetches every
Beleg's context through the Belegwerk, checks every span against the quote
the record already held, and writes one set file for the annotator.  Select
changes no record: no status, no wording, nothing (L4, "Changes: no record").

Which seam: "Aussagewerk to annotator" (L5) — one set, blind or not, as Owner's
description says.  Its form (L6): a set file in JSON Lines, one per sitting,
shaped by the rubric in force; here Contract E §E.1.1, nine keys per record
and nine per Beleg.  Two files are written beside it and never cross that
seam: the key file — confidence, tier, kind, origin, home file, the scoring
half, kept out of the set so the sitting stays blind — and the plan, which
says what was drawn, what was left out and for which reason, under which
seed, through which Belegwerk trace.

Four rules this command exists to keep.

*A span is bytes from the document or it is not a span.*  Every span is
fetched through the Belegwerk and compared against the quote its record
recorded — a string this run did not produce — with the printed pages
agreeing.  cite's own answer is read for what it verifies (found, status,
one exact locator on the expected offsets), never as a self-reported flag:
the two defects that have actually happened, an anchor resolved store-wide
instead of per source note and a summary with an editorial ellipsis put in
place of a passage, both show up exactly here.  A table Beleg is checked the
same way through table(): the row and column must select exactly one cell and
that cell must still hold the value the record recorded.  It reaches Owner as its
selector — "Tabelle <index> · Zeile <row> · Spalte <column>: <value>", no
context around it, badged `table` — because a table value is referenced by
table selector, never by flattened row text (L2).

*All or nothing.*  One span that does not check refuses the whole set, with
every failure named.  A set Owner can rule on is one where he need not wonder
which item was checked.

*A skip is not a decision.*  An id whose latest ruling is skip returns to the
pool and comes back with twice the context window; every other ruling retires
its id from future draws automatically, with no list for anyone to forget.
Which context is wide enough after a skip is L4 Open 5 and is not decided
here: the window is a constant of this module, printed in the plan.

*Nothing in a set invites ruling one item by remembering another.*  The set
carries no confidence, no tier, no origin unless Owner asks for them by name
(--not-blind), and the key check fails closed on any field the shape it is
written in does not list.

One disagreement, decided in favour of the program that reads the file.
Contract E §E.1.1's text asks for nine keys per Beleg — the six below plus
paper_id, pdf_page and geometry.  The annotator that actually serves the
sitting checks for exactly the six, refuses a file that carries more, and
every set Owner has ruled so far carried six.  So six is what this command
writes, and nine waits behind --beleg-keys nine for the day the annotator
takes it.  The annotator wins until someone changes it; which of the two
moves is for Owner to say.

Select changes no record, and over the database it still changes none: it
registers the sitting it just served — the task file, the kind, how many
records went in front of Owner — so that "still open" (served more than ruled)
survives a store whose phase-1 task files are gone.  That is the act's own
bookkeeping, and it is one commit like every other act (L6).

Every path is relative to the store root (ruled 2026-08-31).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import persons, profile
from . import store as store_module
from .store import Statement, Store, StoreError, dump_jsonl, id_sort_key, write_atomic

# system/ on the path so the two phases this command supersedes stay ONE
# definition rather than a copy that can drift.  export_task_file's plan and
# build are retired as commands; its anchor logic and its key sets are the
# record of how a Beleg is located and which keys a set file may carry, and
# they are imported here, not restated.
_SYSTEM = Path(__file__).resolve().parents[1]
if str(_SYSTEM) not in sys.path:
    sys.path.insert(0, str(_SYSTEM))

from export_task_file import (  # noqa: E402  (after the path insert, on purpose)
    BELEG_KEYS as BELEG_KEYS_NINE,
    RECORD_KEYS,
    anchor_index,
    norm_ws,
    self_locating,
)

# The two shapes a Beleg is written in.  Six is what the annotator checks
# for and what every ruled set has carried; nine is the contract's text,
# the same six plus paper_id, pdf_page and geometry.  A set is written in
# one shape or the other, whole, and the blind check is made against that
# shape, so a key from the other one cannot slip in unnoticed.
BELEG_KEYS_SIX = ("pre_context", "span", "post_context", "work", "printed_pages", "badges")
BELEG_SHAPES = {"six": BELEG_KEYS_SIX, "nine": tuple(BELEG_KEYS_NINE)}
DEFAULT_BELEG_SHAPE = "six"

# The window Owner reads around a span, and what a returning skip gets instead.
# L4 Open 5 asks how much wider a skip must be and who decides; until he
# rules, twice is the number, and the plan says so out loud.
CONTEXT_CHARS = 500
SKIP_CONTEXT_FACTOR = 2

# The strata of the draw when the pool carries them.  Confidence is the
# proposer's, never Owner's, which is why it steers the draw and never enters
# the set.
CONFIDENCE_ORDER = ("hoch", "mittel", "niedrig")

DEFAULT_LIMIT = 10
DEFAULT_SEED = 1

# A run name becomes three file names.  L4: no state is carried by a file
# name — but a file name must still be one.
RUN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


# --- what the description selects -------------------------------------------


def resolve_home(store: Store, name: str) -> str:
    """A home file by its store-relative path or by its bare name (as ask does)."""
    if name in store.homes:
        return name
    hits = [home for home in store.homes if home.rsplit("/", 1)[-1] == name]
    if len(hits) == 1:
        return hits[0]
    raise StoreError(
        f"no home file {name!r} in this store. Home files: " + ", ".join(store.homes)
    )


def latest_home(store: Store) -> str:
    """The newest ingestion, by the door's ingest_ naming or else by mtime.

    "The latest harvest" is a description Owner gives (L4, Select).  When the
    door's own ingestions are there they are what "latest" means; before
    that, the newest home file by modification time is the honest reading,
    and the plan records which file it was.
    """
    if not store.homes:
        raise StoreError("this store has no home file to call the latest")
    ingested = [home for home in store.homes if home.rsplit("/", 1)[-1].startswith("ingest_")]
    pool = ingested or store.homes

    def when(home: str):
        """How recent this home file is; a name whose file is gone sorts last."""
        try:
            return (1, (store.root / home).stat().st_mtime, home)
        except OSError:
            # The store is the database and the phase-1 file this home names is
            # no longer on disk.  Nothing then says when it arrived, so the name
            # decides — deterministically, and the plan records which it was.
            return (0, 0.0, home)

    return max(pool, key=when)


def ruled_ids(store: Store) -> tuple[dict, set]:
    """(id -> the ruling that retires it, ids whose latest ruling is skip).

    Every rulings file under checks/ is read, in file order, which is the
    order the sittings happened.  A non-skip ruling retires its id from
    future draws — automatically, so that no list of exclusions has to be
    remembered.  A skip retires nothing: the record was seen and not
    decided, and it returns (L4 rule 4, the owner).
    """
    retired: dict = {}
    latest: dict = {}
    for ruling in store_module.load_rulings(store.root):
        rid, response = ruling.get("id"), ruling.get("response")
        if not isinstance(rid, str):
            continue
        latest[rid] = ruling
        if response != "skip":
            retired[rid] = ruling
    skipped = {rid for rid, ruling in latest.items() if ruling.get("response") == "skip"}
    for statement in store.statements:
        ruling = statement.record.get("ruling")
        if not isinstance(ruling, dict):
            continue
        if ruling.get("response") == "skip":
            skipped.add(statement.id)
        elif ruling.get("response") is not None and statement.id not in retired:
            retired[statement.id] = dict(ruling, id=statement.id, _run=ruling.get("run"))
    return retired, skipped - set(retired)


def described(
    store: Store,
    topic: list[str] | None = None,
    skipped: bool = False,
    latest: bool = False,
    home: str | None = None,
    ids: list[str] | None = None,
    skipped_ids: set | None = None,
    topic_all: bool = False,
) -> tuple[list[Statement], dict]:
    """The union of the selectors: everything Owner's description names.

    Each selector is a way of saying which records he means; giving two of
    them means both sets.  A description with no selector at all means the
    whole inbox, and the plan says so.
    """
    selectors: dict = {}
    if topic:
        selectors["topic"] = list(topic)
        if topic_all and len(topic) >= 2:
            selectors["topic_all"] = True
    if skipped:
        selectors["skipped"] = True
    if latest:
        selectors["latest"] = latest_home(store)
    if home:
        selectors["file"] = resolve_home(store, home)
    if ids:
        selectors["ids"] = list(ids)

    if not selectors:
        return list(store.statements), {"everything": True}

    skipped_ids = skipped_ids or set()
    wanted: dict = {}
    for statement in store.statements:
        hit = False
        if "topic" in selectors:
            haystack = " ".join(
                [statement.text] + [label for _, label in store.term_labels(statement)]
            ).casefold()
            join = all if selectors.get("topic_all") else any
            if join(word.casefold() in haystack for word in selectors["topic"]):
                hit = True
        if "skipped" in selectors and statement.id in skipped_ids:
            hit = True
        if "latest" in selectors and statement.home == selectors["latest"]:
            hit = True
        if "file" in selectors and statement.home == selectors["file"]:
            hit = True
        if "ids" in selectors and statement.id in set(selectors["ids"]):
            hit = True
        if hit:
            wanted[statement.id] = statement
    missing = [
        rid for rid in selectors.get("ids", []) if rid not in {s.id for s in store.statements}
    ]
    if missing:
        raise StoreError("no statement with id: " + ", ".join(missing))
    return list(wanted.values()), selectors


# --- which of them can be served --------------------------------------------


def through_register(root: Path, beleg: dict, registers: dict) -> tuple[dict | None, str]:
    """A Beleg without its own locator, resolved in the register it names.

    Scoped to the ONE file the Beleg names, never store-wide: E-anchors are
    numbered per source note, so E01 exists nine times over in this store
    pointing at seven different documents, and a name resolved across files
    binds a statement to whichever passage the glob reached first.
    """
    anchor = beleg.get("evidence_anchor") or beleg.get("evidence_id")
    source = beleg.get("source")
    if not anchor:
        return None, "no locator on the Beleg and no evidence anchor"
    if not source:
        return None, f"anchor {anchor!r} names no source"
    clean = str(source).lstrip("./")
    if not clean.endswith(".jsonl"):
        return None, f"anchor {anchor!r} points at {clean}, a note rather than an evidence register"
    if not (root / clean).exists():
        return None, f"evidence register {clean} is not in this store"
    if clean not in registers:
        try:
            registers[clean] = anchor_index(root, clean)
        except (OSError, SystemExit, json.JSONDecodeError) as error:
            registers[clean] = {}
            return None, f"evidence register {clean} cannot be read ({error})"
    entry = registers[clean].get(anchor)
    if entry is None:
        return None, f"anchor {anchor!r} is not in {clean}, or carries no document offsets"
    if not entry.get("quote"):
        return None, f"anchor {anchor!r} in {clean} records no quote to check a span against"
    return dict(entry), ""


def table_locator(beleg: dict) -> dict | None:
    """A Beleg that names a table cell locates from its own content too.

    The same rule as `self_locating`, for the other Beleg shape (Owner,
    2026-09-02): document, table index, row and column headers and the value
    that stood in the cell — everything the fetch needs to ask for that one
    cell again and compare what comes back.  Its anchor is the selector, which
    cannot collide the way E-numbers do.
    """
    doc, index = beleg.get("doc_id"), beleg.get("table")
    row, column, value = beleg.get("row"), beleg.get("column"), beleg.get("value")
    if not doc or index is None or row is None or column is None or value is None:
        return None
    return {
        "kind": "table",
        "anchor": f"{doc}:table{index}:{row}/{column}",
        "doc_id": doc,
        "table": index,
        "row": row,
        "column": column,
        "value": value,
        "printed_pages": beleg.get("printed_pages") or [],
        "from": "the beleg itself",
    }


def locate_belege(root: Path, statement: Statement, registers: dict) -> tuple[list, list]:
    """(locators that resolve, the Belege that do not, with the reason).

    A locator is a passage this run did not invent: document, offsets and
    the recorded quote, either from the Beleg itself or from the register
    the Beleg names.  The printed pages the record states are compared
    against the register's; disagreement means the anchor resolved to the
    wrong passage, and the Beleg is refused rather than shown.
    """
    located, refused = [], []
    for position, beleg in enumerate(statement.belege, 1):
        own = table_locator(beleg) or self_locating(beleg)
        if own is not None:
            locator, why = dict(own), ""
        else:
            locator, why = through_register(root, beleg, registers)
        if locator is None:
            refused.append({"beleg": position, "reason": why})
            continue
        stated = [str(p) for p in (beleg.get("printed_pages") or [])]
        recorded = [str(p) for p in (locator.get("printed_pages") or [])]
        if stated and recorded and stated != recorded:
            refused.append(
                {
                    "beleg": position,
                    "reason": f"printed pages {stated} on the record, {recorded} at "
                    f"{locator['anchor']} — the anchor resolves to another passage",
                }
            )
            continue
        locator["work"] = beleg.get("work") or locator.get("work") or ""
        locator["printed_pages"] = stated or recorded
        located.append(locator)
    return located, refused


def candidates(
    store: Store,
    wanted: list,
    status: str,
    retired: dict,
    registers: dict,
    explicit: set | None = None,
):
    """(the records that can be served, the ones kept out with their reason).

    Nothing is dropped in silence.  A record the description names and the
    draw cannot use leaves a line in the plan saying which of the three
    reasons it was: already ruled, not in the served status, or carrying no
    Beleg that locates.

    `explicit` is the ids Owner named himself.  L4: records already ruled stay
    out "unless the description asks for them" — and naming an id IS asking
    for it.  A named id is therefore served with its earlier ruling shown
    beside it, in the plan and on the screen, so that nobody re-serves a
    decided record without seeing that it was decided.  The status filter is
    not lifted by naming: another status still needs --status.
    """
    explicit = explicit or set()
    pool, kept_out = [], []
    for statement in sorted(wanted, key=lambda s: id_sort_key(s.id)):
        previously = None
        if statement.id in retired:
            ruling = retired[statement.id]
            where = ruling.get("_run") or ruling.get("run") or "an earlier sitting"
            if statement.id not in explicit:
                kept_out.append(
                    {
                        "id": statement.id,
                        "reason": f"already ruled: {ruling.get('response')} in {where}",
                    }
                )
                continue
            previously = {
                "response": ruling.get("response"),
                "run": where,
                "note": (
                    f"previously ruled: {ruling.get('response')} in {where}, "
                    "served on explicit request"
                ),
            }
        if statement.status != status:
            kept_out.append(
                {
                    "id": statement.id,
                    "reason": f"status {statement.status!r}; the set serves {status!r} only",
                }
            )
            continue
        located, refused = locate_belege(store.root, statement, registers)
        if not located:
            why = "; ".join(f"Beleg {r['beleg']}: {r['reason']}" for r in refused) or (
                "no Beleg on the record"
            )
            kept_out.append({"id": statement.id, "reason": f"no Beleg that locates — {why}"})
            continue
        pool.append(
            {
                "statement": statement,
                "locators": located,
                "refused": refused,
                "previously_ruled": previously,
            }
        )
    return pool, kept_out


# --- the draw ---------------------------------------------------------------


def draw(pool: list, limit: int, seed: int) -> list:
    """`limit` records, stratified by the proposer's confidence when it varies.

    The same seed over the same pool draws the same set, which is what makes
    a sitting repeatable and an error rate readable.  Where a pool carries
    two or more confidence levels the draw is spread over them evenly, the
    way the calibration sittings were cut; where it carries one, it is a
    plain sample.  Confidence steers the draw and never enters the set.
    """
    # The pool arrives sorted from `candidates`, and over the database rows
    # have no inherent order.  Sorting here as well makes the seeded draw
    # reproducible whatever handed the pool over: the seed decides the sample,
    # never the order the backend happened to answer in.
    pool = sorted(pool, key=lambda row: id_sort_key(row["statement"].id))
    if limit is not None and limit >= 0 and len(pool) <= limit:
        return pool

    levels: dict = {}
    for row in pool:
        levels.setdefault(row["statement"].record.get("confidence"), []).append(row)
    order = [level for level in CONFIDENCE_ORDER if levels.get(level)]
    order += sorted(
        (level for level in levels if level not in CONFIDENCE_ORDER),
        key=lambda level: (level is None, str(level)),
    )

    rng = random.Random(seed)
    shuffled = {
        level: rng.sample(
            sorted(levels[level], key=lambda row: id_sort_key(row["statement"].id)),
            len(levels[level]),
        )
        for level in order
    }
    if len(order) < 2:
        picked = shuffled[order[0]][:limit]
        return sorted(picked, key=lambda row: id_sort_key(row["statement"].id))

    base, rest = divmod(limit, len(order))
    quota = {level: base + (1 if n < rest else 0) for n, level in enumerate(order)}
    picked = []
    for level in order:
        picked += shuffled[level][: quota[level]]
    if len(picked) < limit:  # a thin stratum gives its share back to the others
        for level in order:
            for row in shuffled[level][quota[level]:]:
                if len(picked) >= limit:
                    break
                picked.append(row)
    return sorted(picked, key=lambda row: id_sort_key(row["statement"].id))


# --- the fetch, and the check that is not self-reported ---------------------


def open_door(trace_hint: str = "aussagewerk-select"):
    """The Belegwerk's door on loopback."""
    from belegwerk_client import Door  # imported here: only a fetch needs the server

    return Door(trace_hint)


def trace_of(door) -> str | None:
    """instructions() first, and the trace id it issues from then on.

    The Belegwerk's brief asks for it before any work, and every later call
    carries that trace id, so the register the notes are built from has no
    holes where a script called instead of an agent.  It is asked of every
    door, the injected one included: calling through code changes who dials,
    not what the contract asks for.
    """
    answer = door.call("instructions")
    trace = answer.get("trace_id") if isinstance(answer, dict) else None
    if trace:
        door.trace = trace
    return trace or getattr(door, "trace", None)


def in_shape(beleg: dict, shape: str) -> dict:
    """The Beleg cut down to the keys the chosen shape lists, and checked."""
    keys = BELEG_SHAPES[shape]
    out = {key: beleg[key] for key in keys}
    if set(out) != set(keys):
        raise StoreError(
            f"a Beleg for the set does not carry the {shape} keys: "
            + ", ".join(sorted(set(out) ^ set(keys)))
        )
    return out


def fetch_table_beleg(door, locator: dict, shape: str) -> tuple[dict | None, dict]:
    """One table Beleg fetched and checked; the same two answers as a passage.

    The check is table()'s cell, not table()'s word for it: the row and column
    must select exactly one cell and that cell's value must still be the value
    the record recorded.  A value that has changed refuses the whole set, for
    the same reason a span that has moved does — Owner would be ruling on
    something other than what the record says.

    What Owner sees is the selector and the value, not a flattened row: the span
    is "Tabelle <index> · Zeile <row> · Spalte <column>: <value>" and there is
    no context around a cell, so pre and post are empty.
    """
    line = {
        "id": None,
        "anchor": locator["anchor"],
        "doc_id": locator["doc_id"],
        "kind": "table",
        "window": 0,  # a cell has no surrounding window to widen
        "problems": [],
    }
    answer = door.call(
        "table",
        doc_id=locator["doc_id"],
        index=locator["table"],
        row=locator["row"],
        column=locator["column"],
    )
    cells = [cell for cell in (answer.get("cells") or []) if isinstance(cell, dict)]
    if len(cells) != 1:
        line["problems"].append(
            f"row {locator['row']!r} and column {locator['column']!r} select "
            f"{len(cells)} cells in table {locator['table']}, expected exactly one"
        )
        cell = {}
    else:
        cell = cells[0]
        if cell.get("value") != locator["value"]:
            line["problems"].append(
                "the cell is not the recorded value\n"
                f"      fetched : {str(cell.get('value'))[:120]!r}\n"
                f"      recorded: {str(locator['value'])[:120]!r}"
            )

    source = answer.get("source") if isinstance(answer.get("source"), dict) else {}
    route = answer.get("route") or source.get("route")
    fetched_pages = [
        str(page) for page in (cell.get("printed_pages") or []) if page is not None
    ] or [str(page) for page in (answer.get("printed_pages") or []) if page is not None]
    stated_pages = [str(p) for p in (locator.get("printed_pages") or [])]
    if stated_pages and fetched_pages != stated_pages:
        line["problems"].append(
            f"printed pages {fetched_pages} in the Belegwerk, {stated_pages} on the record"
        )
    line["route"] = route
    line["printed_pages"] = fetched_pages or stated_pages
    if line["problems"]:
        return None, line

    pages = [p for p in (cell.get("pages") or []) if isinstance(p, int)]
    beleg = {
        "pre_context": "",
        "span": (
            f"Tabelle {locator['table']} · Zeile {locator['row']} · "
            f"Spalte {locator['column']}: {locator['value']}"
        ),
        "post_context": "",
        "work": locator.get("work") or "",
        "printed_pages": line["printed_pages"],
        # By material: `table` says this is a value read out of a table rather
        # than a sentence read out of running text, and `ocr` still says by
        # which route the page was read.
        "badges": ["table"] + (["ocr"] if route == "ocr" else []),
        "paper_id": None,
        "pdf_page": min(pages) + 1 if pages else None,
        "geometry": None,
    }
    return in_shape(beleg, shape), line


def fetch_beleg(
    door, locator: dict, window: int, shape: str = DEFAULT_BELEG_SHAPE
) -> tuple[dict | None, dict]:
    """One Beleg fetched and checked; (the Beleg for the set, the check line).

    The check is not cite's word for it.  found, status, exactly one exact
    locator on the expected offsets, the span whitespace-equal to the quote
    the record recorded, and the printed pages agreeing — anything short of
    that is a problem, and one problem refuses the whole set.

    A table Beleg is checked the other way, through table(); everything else
    about it is the same, down to one problem refusing the whole set.

    `shape` is six or nine keys; everything is fetched either way and the
    three the annotator refuses are dropped again unless they were asked
    for, so the two shapes cannot carry different content.
    """
    if locator.get("kind") == "table":
        return fetch_table_beleg(door, locator, shape)
    doc = locator["doc_id"]
    anchor = locator["anchor"]
    quote = locator.get("quote") or ""
    start, end = locator["text_start"], locator["text_end"]
    line = {
        "id": None,
        "anchor": anchor,
        "doc_id": doc,
        "window": window,
        "problems": [],
    }

    read = door.call("read", doc_id=doc, start=start, end=end, context_chars=window)
    text = read.get("text") or ""
    span = read.get("selection_text")
    at = read.get("selection_start_in_text")
    to = read.get("selection_end_in_text")
    if not isinstance(span, str) or not isinstance(at, int) or not isinstance(to, int):
        line["problems"].append("read returned no selection to cut a context around")
        return None, line
    pre_context, post_context = text[:at], text[to:]

    cite = door.call(
        "cite", doc_id=doc, quote=quote, expected_start=start, expected_end=end
    )
    if not cite.get("found"):
        line["problems"].append("cite does not find the recorded quote in the document")
    if cite.get("status") != "verified":
        line["problems"].append(f"cite status {cite.get('status')!r}, not 'verified'")
    exact = [
        loc
        for loc in (cite.get("locators") or [])
        if isinstance(loc, dict) and loc.get("exact")
    ]
    if len(exact) != 1:
        line["problems"].append(f"{len(exact)} exact locators, expected exactly one")
        locator_pages = []
    else:
        found = exact[0]
        if (found.get("text_start"), found.get("text_end")) != (start, end):
            line["problems"].append(
                f"cite locates the quote at {found.get('text_start')}–{found.get('text_end')}, "
                f"the record says {start}–{end}"
            )
        locator_pages = [str(p) for p in (found.get("printed_pages") or [])]
    if norm_ws(span) != norm_ws(quote):
        line["problems"].append(
            "the span is not the recorded quote\n"
            f"      fetched : {span[:120]!r}\n"
            f"      recorded: {quote[:120]!r}"
        )

    fetched_pages = locator_pages or [str(p) for p in (read.get("printed_pages") or [])]
    stated_pages = [str(p) for p in (locator.get("printed_pages") or [])]
    if stated_pages and fetched_pages != stated_pages:
        line["problems"].append(
            f"printed pages {fetched_pages} in the Belegwerk, {stated_pages} on the record"
        )

    route = cite.get("route") or read.get("route")
    line["route"] = route
    line["printed_pages"] = fetched_pages or stated_pages
    if line["problems"]:
        return None, line

    pages = [p for p in (read.get("pages") or []) if isinstance(p, int)]
    beleg = {
        "pre_context": pre_context,
        "span": span,
        "post_context": post_context,
        "work": locator.get("work") or "",
        "printed_pages": line["printed_pages"],
        # By material, not by ugliness: every OCR-route Beleg carries the
        # badge, or the badge teaches Owner to read it as a warning.
        "badges": ["ocr"] if route == "ocr" else [],
        # Contract E §E.1.1's three newer keys, written only in the nine-key
        # shape: the annotator refuses a file that carries them (2026-09-01),
        # so the six above are what a sitting is served in.  pdf_page is the
        # 1-based position in the PDF (Contract B §B.7's page_index + 1);
        # paper_id and geometry stay null — nothing here knows the
        # annotator's pdf-root, and a guessed one opens the wrong page.
        "paper_id": None,
        "pdf_page": min(pages) + 1 if pages else None,
        "geometry": None,
    }
    return in_shape(beleg, shape), line


# --- the set file -----------------------------------------------------------


def provenance_of(statement: Statement, run: str, blind: bool) -> str:
    """What the set says about where an item came from.

    Blind by default: the run and nothing else.  With --not-blind Owner asked
    to see the proposer's confidence and the item's origin, so they are
    written out in words rather than in a code he would have to look up.
    """
    if blind:
        return f"aussagewerk select {run}"
    origin = statement.record.get("origin") or "Herkunft nicht vermerkt"
    confidence = statement.record.get("confidence") or "nicht vermerkt"
    known = persons.names() or {store_module.owner_token(): store_module.owner_name()}
    words = {"llm": "vom Modell vorgeschlagen"}
    for owner, name in known.items():
        words[owner] = f"{name} formuliert"
        words[f"{owner}+llm"] = f"{profile.genitive(name)} Entwurf, vom Modell vervollständigt"
    author = words.get(statement.record.get("statement_author"), "Autor nicht vermerkt")
    return (
        f"aussagewerk select {run} · Herkunft: {origin} · "
        f"Vertrauen des Vorschlags: {confidence} · {author}"
    )


def keys_of(node) -> set:
    """Every key name anywhere in the set file.

    Test for the KEY, not for a substring: "tier" occurs inside orientiert,
    resultiert and konfrontiert, and a check that cries wolf on every German
    sheet cannot report a real leak.  The allowlist is the key set of the
    shape being written, so anything unanticipated fails closed — including
    a key of the other Beleg shape.
    """
    if isinstance(node, dict):
        return set(node) | {key for value in node.values() for key in keys_of(value)}
    if isinstance(node, list):
        return {key for value in node for key in keys_of(value)}
    return set()


def build_set(
    drawn: list,
    belege: dict,
    run: str,
    topic: list | None,
    blind: bool,
    shape: str = DEFAULT_BELEG_SHAPE,
):
    """(the set file's rows, the key file's rows)."""
    beleg_keys = BELEG_SHAPES[shape]
    task, key = [], []
    for row in drawn:
        statement = row["statement"]
        item = {
            "id": statement.id,
            "text": statement.text,
            # schema.json: text_lang absent means German; Contract E needs
            # the key, so the default is materialised rather than left out.
            "text_lang": statement.record.get("text_lang") or "de",
            "belege": belege[statement.id],
            # Owner's own generating question and the merge rubric are their
            # own runs; every sheet so far carried null here.
            "frage": None,
            "merge_candidate": None,
            "relevance": None,
            "topic": " ".join(topic) if topic else None,
            "provenance": provenance_of(statement, run, blind),
        }
        if list(item) != list(RECORD_KEYS):
            raise StoreError(
                f"{statement.id}: the set record does not carry Contract E's nine keys"
            )
        task.append(item)
        key.append(
            {
                "id": statement.id,
                "confidence": statement.record.get("confidence"),
                "confidence_basis": statement.record.get("confidence_basis"),
                "tier": statement.record.get("tier"),
                "kind": statement.record.get("kind"),
                "origin": statement.record.get("origin"),
                "home": statement.home,
                "blind": blind,
                "previously_ruled": row.get("previously_ruled"),
            }
        )
    leaked = sorted(keys_of(task) - set(RECORD_KEYS) - set(beleg_keys))
    if leaked:
        raise StoreError(
            f"the set carries fields the {shape}-key shape does not list: "
            + ", ".join(leaked)
        )
    return task, key


def paths_for(root: Path, run: str) -> dict:
    """The three files a sitting is served as, under checks/.

    The set file that crosses the seam to the annotator, the key file kept out
    of it so the sitting stays blind, and the plan that says what was drawn.
    Store-relative, like every path inside a store.
    """
    return {
        "task": root / "checks" / f"task_{run}.jsonl",
        "key": root / "checks" / f"{run}_key.jsonl",
        "plan": root / "checks" / f"_plan_{run}.json",
    }


# --- naming a sitting Owner leaves unnamed ---------------------------------------


def sitting_names_from_files(root: Path) -> set:
    """Sitting names carried by a task or a rulings file under checks/.

    Either file alone counts: a sitting still open has a task file and no
    rulings file yet.  Only these two prefixes are asked — not the key file
    or the plan, which are never the only record of a sitting's name.
    """
    checks = root / "checks"
    if not checks.is_dir():
        return set()
    names: set = set()
    for prefix, pattern in (("task_", "task_*.jsonl"), ("rulings_", "rulings_*.jsonl")):
        for path in checks.glob(pattern):
            stem = path.stem  # drops .jsonl
            if stem.startswith(prefix):
                names.add(stem[len(prefix):])
    return names


def existing_sitting_names(root: Path) -> set:
    """Every sitting name this store already knows, database and files together.

    The union, not either alone: the `sittings` table may hold a name whose
    phase-1 files are gone (store.py's `rulings_files` documents exactly that
    store), and a store still on files has no table at all.  Either naming a
    sitting is reason enough for the next draw to count past its number.
    """
    names = sitting_names_from_files(root)
    if store_module.choose_backend(root) == "dolt":
        names |= {
            row["name"]
            for row in store_module.dolt_rows(root, "SELECT `name` FROM `sittings`", ("name",))
            if row.get("name")
        }
    return names


def next_sitting_name(names, prefix: str) -> str:
    """`prefix_<n+1>`, zero-padded as the store's own names are (batch_05 follows batch_04).

    n is the highest number carried by an existing `prefix_<n>` name — a gap
    (batch_02, batch_05 present) is not a next number, only the highest is
    A store with
    none yet starts at 01.  A name of another prefix, or not numbered at all,
    does not count.
    """
    pattern = re.compile(r"^" + re.escape(prefix) + r"_(\d+)$")
    highest = 0
    for name in names:
        match = pattern.match(name)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}_{highest + 1:02d}"


# --- registering the sitting in the database (L6 phase two) -----------------


def sitting_kind(run: str) -> str:
    """batch_04 -> batch, calibration_02 -> calibration — the import's reading."""
    return run.rsplit("_", 1)[0] if "_" in run else run


def register_sitting(root: Path, run: str, task_file: str, served: int) -> dict:
    """One row in `sittings`, so "still open" survives the phase-1 files.

    A sitting is open while more records were served than ruled.  Over the
    files that is the task file counted against the rulings file; a store that
    has moved has neither, so Select writes its half of the row here and Apply
    writes the other half later.  Select changes no record (L4) — a sitting is
    not a record, it is the act's own bookkeeping.
    """
    added = store_module.ensure_sitting_columns(root)
    row = {
        "name": run,
        "rulings_file": None,
        "task_file": task_file,
        "kind": sitting_kind(run),
        "served": served,
        "imported_at": None,
        "applied_at": None,
    }
    script = store_module.upsert_sql(
        "sittings",
        store_module.SITTING_COLUMNS,
        [row],
        ("task_file", "kind", "served"),
    )
    message = f"select: sitting {run} · {served} served"
    if added:
        message += " · schema: sittings." + ", sittings.".join(added)
    commit = store_module.dolt_act(root, script, message)
    return {"row": row, "added": added, "commit": commit}


def describe(selectors: dict) -> str:
    """Owner's description, back in words, for the screen and for the plan."""
    if selectors.get("everything"):
        return "everything in the served status (no selector given)"
    parts = []
    if "topic" in selectors:
        joiner = " + " if selectors.get("topic_all") else " or "
        parts.append("topic " + joiner.join(selectors["topic"]))
    if "skipped" in selectors:
        parts.append("the skipped ones")
    if "latest" in selectors:
        parts.append(f"the latest home file ({selectors['latest']})")
    if "file" in selectors:
        parts.append(f"the file {selectors['file']}")
    if "ids" in selectors:
        parts.append("the ids " + ", ".join(selectors["ids"]))
    return " · ".join(parts)


# --- the command ------------------------------------------------------------


def run(args, door=None) -> int:
    """Draw the set Owner described, verify every span, serve the sitting.

    The act Select (L4): it changes no record.  Every Beleg's span is fetched
    through the Belegwerk and compared against the quote the record already
    held, and one span that does not check refuses the whole set.  Without
    --write it draws and verifies and writes nothing.

    Without --run, the sitting names itself: batch_<n+1> (or calibration_<n+1>
    with --calibration). An explicit --run NAME is always used as given.
    """
    root = Path(args.store)
    run_name = getattr(args, "run", None)
    if run_name is None:
        prefix = "calibration" if getattr(args, "calibration", False) else "batch"
        run_name = next_sitting_name(existing_sitting_names(root), prefix)
    args.run = run_name
    if not RUN_NAME.fullmatch(args.run or ""):
        raise StoreError(
            f"run name {args.run!r} is not usable as a file name "
            "(letters, digits, dot, dash, underscore)"
        )
    store = store_module.load_store(root)
    store.require_unique_ids()

    status = getattr(args, "status", None) or "proposed"
    if status not in store.statuses:
        raise StoreError(
            f"unknown status {status!r}. The vocabulary is: " + ", ".join(store.statuses)
        )
    limit = DEFAULT_LIMIT if getattr(args, "limit", None) is None else args.limit
    seed = DEFAULT_SEED if getattr(args, "seed", None) is None else args.seed
    blind = not getattr(args, "not_blind", False)
    shape = getattr(args, "beleg_keys", None) or DEFAULT_BELEG_SHAPE
    if shape not in BELEG_SHAPES:
        raise StoreError(
            f"unknown Beleg shape {shape!r}. It is six (what the annotator "
            "accepts) or nine (the contract's text)."
        )

    # A sitting is served once, and a dry run for a name already taken would
    # be a rehearsal for a refusal.  Both modes stop here.
    where = paths_for(root, args.run)
    for name, path in where.items():
        if path.exists():
            raise StoreError(
                f"{path.relative_to(root)} is already there — a sitting is served once. "
                "Choose another --run."
            )

    retired, skipped_ids = ruled_ids(store)
    wanted, selectors = described(
        store,
        topic=getattr(args, "topic", None),
        skipped=getattr(args, "skipped", False),
        latest=getattr(args, "latest", False),
        home=getattr(args, "file", None),
        ids=getattr(args, "ids", None),
        skipped_ids=skipped_ids,
        topic_all=getattr(args, "topic_all", False),
    )
    registers: dict = {}
    explicit = set(getattr(args, "ids", None) or [])
    pool, kept_out = candidates(store, wanted, status, retired, registers, explicit)
    drawn = draw(pool, limit, seed)

    print(
        f"select {args.run} · {'blind' if blind else 'NOT blind (--not-blind)'} · "
        f"limit {limit} · seed {seed} · {shape} Beleg keys"
    )
    print("  description: " + describe(selectors))
    print(
        f"  {len(wanted)} named by the description · {len(pool)} servable · "
        f"{len(kept_out)} kept out · {len(drawn)} drawn"
    )
    for row in drawn:
        statement = row["statement"]
        note = f" · {len(row['refused'])} Beleg not locatable" if row["refused"] else ""
        wide = " · returning skip, double window" if statement.id in skipped_ids else ""
        print(
            f"    {statement.id:<10} {statement.home:<28} "
            f"{len(row['locators'])} Beleg{note}{wide}"
        )
        if row.get("previously_ruled"):
            print(f"      {row['previously_ruled']['note']}")
    if kept_out:
        print("  kept out:")
        for entry in kept_out:
            print(f"    {entry['id']:<10} {entry['reason']}")

    if not drawn:
        print("\nnothing to serve — the description selects no servable record.")
        return 1

    belege: dict = {}
    checks: list = []
    failures: list = []
    try:
        if door is None:
            door = open_door()
        trace = trace_of(door)
        for row in drawn:
            statement = row["statement"]
            window = CONTEXT_CHARS * (
                SKIP_CONTEXT_FACTOR if statement.id in skipped_ids else 1
            )
            rows = []
            for locator in row["locators"]:
                beleg, line = fetch_beleg(door, locator, window, shape)
                line["id"] = statement.id
                checks.append(line)
                if beleg is None:
                    failures.append(line)
                else:
                    rows.append(beleg)
            belege[statement.id] = rows
    except (RuntimeError, OSError) as error:
        # No Belegwerk, no set: a span nobody fetched cannot be checked, and a
        # set with an unchecked span is the one thing this command may not
        # write (L4, "Never: a span vouched for only by the side that fetched
        # it").
        raise StoreError(
            f"the Belegwerk did not answer ({error}). It runs on 127.0.0.1:"
            f"{profile.port('door_port')} (services.door_port); nothing was written."
        ) from error

    print(f"\n  verification through the Belegwerk (trace {trace}):")
    for line in checks:
        if line["problems"]:
            print(f"    {line['id']:<10} {line['anchor']}  REFUSED")
            for problem in line["problems"]:
                print(f"      {problem}")
        else:
            print(
                f"    {line['id']:<10} {line['anchor']}  span = recorded quote · "
                f"printed {', '.join(line['printed_pages']) or 'none'} · "
                f"{line.get('route')} · window {line['window']}"
            )

    if failures:
        print(
            f"\n{len(failures)} of {len(checks)} spans did not check out. "
            "The set is refused whole: a set Owner can rule on is one where he need "
            "not wonder which item was checked."
        )
        return 1

    task, key = build_set(
        drawn, belege, args.run, getattr(args, "topic", None), blind, shape
    )
    plan = {
        "run": args.run,
        "made": datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
            "+00:00", "Z"
        ),
        "selectors": selectors,
        "status": status,
        "seed": seed,
        "limit": limit,
        "blind": blind,
        "beleg_keys": shape,
        "context_chars": CONTEXT_CHARS,
        "context_chars_returning_skip": CONTEXT_CHARS * SKIP_CONTEXT_FACTOR,
        "trace_id": trace,
        "named_by_description": len(wanted),
        "pool_size": len(pool),
        "drawn": [
            {
                "id": row["statement"].id,
                "home": row["statement"].home,
                "confidence": row["statement"].record.get("confidence"),
                "anchors": [locator["anchor"] for locator in row["locators"]],
                "belege_not_locatable": row["refused"],
                "returning_skip": row["statement"].id in skipped_ids,
                "previously_ruled": row.get("previously_ruled"),
            }
            for row in drawn
        ],
        "kept_out": kept_out,
        "verification": checks,
        "files": {name: str(path.relative_to(root)) for name, path in where.items()},
    }

    print(
        f"\n{len(task)} records · {sum(len(i['belege']) for i in task)} Belege · "
        f"every span equals the quote its record recorded"
    )
    if not getattr(args, "write", False):
        print("\nDRY RUN — nothing written. Re-run with --write to write the set.")
        return 0

    write_atomic(where["task"], dump_jsonl(task))
    write_atomic(where["key"], dump_jsonl(key))
    write_atomic(where["plan"], json.dumps(plan, ensure_ascii=False, indent=1) + "\n")
    for name in ("task", "key", "plan"):
        print(f"  {name:<5} {where[name].relative_to(root)}")
    if store_module.choose_backend(root) == "dolt":
        registered = register_sitting(
            root, args.run, str(where["task"].relative_to(root)), len(task)
        )
        commit = registered["commit"]
        print(
            f"  sitting {args.run} registered · kind {registered['row']['kind']} · "
            f"{len(task)} served"
        )
        print(
            f"  one commit: {(commit.get('commit_hash') or '?')[:12]} "
            f"{commit.get('message') or ''}"
        )
    return 0


# --- wiring -----------------------------------------------------------------

HELP = "draw a set Owner described and serve it to the annotator (Select, L4)"
DESCRIPTION = """\
Draw the set Owner describes and write it for the annotator.

The description is the union of its selectors: a topic (any of its words
occurs in the sentence or in a term indexed on it; with --and every word
must), the skipped ones, the latest home file, one file, a list of ids.
Only proposed statements are served; every id that carries a ruling other than skip in any sitting stays
out automatically, and a skipped id returns with twice the context window.
Naming an id with --ids is asking for it: a decided record named that way
is served, with its earlier ruling shown beside it.

Without --run, the sitting names itself: batch_<n+1>, or calibration_<n+1>
with --calibration — n the highest number already used, in the sittings
table and in the task/rulings files under checks/ together.  An explicit
--run NAME is always used as given.

Every Beleg is fetched through the Belegwerk and its span checked against
the quote the record recorded, with the printed pages agreeing.  A table
Beleg is checked through table() instead: its row and column must select
exactly one cell and that cell must still hold the recorded value, and it is
served as its selector rather than as flattened row text.  One span or one
cell that does not check refuses the whole set.

The act: Select (L4).  No record changes.
The seam: "Aussagewerk to annotator" (L5) — one set, blind or not, as Owner's
description says.  Blind by default: the set shows nothing about the
proposer's confidence or the item's origin.

Writes nothing without --write: the dry run shows the draw and the
verification first.
"""


def register(subparsers) -> None:
    """Add the select command to the door's command line."""
    parser = subparsers.add_parser(
        "select",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--run", default=None,
        help="the sitting's name, e.g. batch_04; omit to let select name it "
        "batch_<n+1> (or calibration_<n+1> with --calibration)",
    )
    parser.add_argument(
        "--calibration", action="store_true",
        help="with no --run, name the sitting calibration_<n+1> instead of batch_<n+1>",
    )
    parser.add_argument(
        "--topic", nargs="+", default=None, metavar="WORD",
        help="any word occurs in the sentence or in a term indexed on it (OR); "
        "with --and every word must",
    )
    parser.add_argument(
        "--and", dest="topic_all", action="store_true",
        help="--topic: every word must occur (AND) instead of any (OR)",
    )
    parser.add_argument(
        "--skipped", action="store_true",
        help="the records Owner skipped; they come back with twice the context",
    )
    parser.add_argument(
        "--latest", action="store_true", help="the records of the newest home file"
    )
    parser.add_argument("--file", help="one home file, by name or store-relative path")
    parser.add_argument("--ids", nargs="+", default=None, help="these statements")
    parser.add_argument(
        "--status", default="proposed", help="the status served (default: proposed)"
    )
    parser.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT,
        help=f"how many statements (default: {DEFAULT_LIMIT}; calibration sittings: 30)",
    )
    parser.add_argument(
        "--seed", type=int, default=DEFAULT_SEED,
        help=f"the draw's seed, recorded in the plan (default: {DEFAULT_SEED})",
    )
    parser.add_argument(
        "--not-blind", action="store_true",
        help="let the set say the item's origin and the proposer's confidence",
    )
    parser.add_argument(
        "--beleg-keys",
        choices=sorted(BELEG_SHAPES),
        default=DEFAULT_BELEG_SHAPE,
        help="keys per Beleg: six, what the annotator accepts and every ruled "
        "set has carried (default), or nine, the contract's text with "
        "paper_id, pdf_page and geometry",
    )
    parser.add_argument(
        "--write", action="store_true", help="write the set; without it nothing is written"
    )
    parser.set_defaults(handler=run)
