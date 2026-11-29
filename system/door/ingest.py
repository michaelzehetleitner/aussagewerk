"""ingest — statements come into the store.

Which act this realizes: Ingest (L4).  Which seam: "research thread to
Aussagewerk" and "Owner to Aussagewerk" (L5) — the door, a command the agent or
Owner runs, taking the ingestion format in and writing the records.

Three ways in, one door (L4): an agent brings a statement out of a running
thread, an agent brings a finished harvest in a batch, or Owner writes the
statement himself.  ``--by agent`` writes ``proposed`` and nothing else;
``--by OWNER_TOKEN`` (the profile's person.owner_token) writes ``attested``, because the attestation is his at entry, and
``conjectured`` where he has no Beleg (L4 Open 1).  ``--by OWNER_TOKEN --status
proposed`` is his entry held for his later ruling: proposed under his hand,
no ruling row (check_status says where it is refused).

In-process, the Werkbank calls ``enter_records`` (below, "the act, without its
report"): the same act as the command over a file of the same records.

Every Beleg is re-verified in the Belegwerk before entry; an old locator is
never trusted (L4, L5 "Verification").  A re-found statement enters as a
proposed merge carrying its own Beleg, never dropped (L4, hard rule 5).

DRY RUN BY DEFAULT, like apply_rulings.py, and for the same reason: the one
time a rule was applied by hand it hit 157 records instead of 34.  ``--write``
performs the act; without it nothing is touched.

ALL OR NOTHING.  One ingestion is one act: a single refused record or a single
Beleg that does not verify stops the whole file, and the report names every
failure at once.  Over the database that is the transaction's doing: one
START TRANSACTION … COMMIT, then one commit named after the act (L6).  Over
the phase-1 files it is one new file written in one step.

WHERE IT LANDS.  When the store is the database the records go into the
statements, belege and statement_terms tables, and Owner's attestations also
into rulings, under a sitting of their own; no phase-1 file is written and no
phase-1 rulings file either, because the table IS the record there (L6).


The ingestion format — this is the door's contract
--------------------------------------------------

JSON Lines, one record per statement.  The harvest produces it inside the
thread (L6); the door accepts nothing else.  Any key not named here is
refused, so a field nobody designed cannot slip into the store::

    {"text": "<the sentence, verbatim>",
     "text_lang": "de",
     "kind": "causal",
     "belege": [{"doc_id": "zot_…",
                 "text_start": 22495,
                 "text_end": 22916,
                 "quote": "<the exact wording of the passage>",
                 "printed_pages": ["633"]}],
     "terms": ["T-1"],
     "origin": "<free text: which thread or harvest, and when>",
     "statement_author": "llm"}

  text         required; one sentence that can be true or false, verbatim
  text_lang    optional, "de" by default; "en" for English-language claims
  kind         optional; if given, one of schema.json's kind vocabulary
  belege       required, one or more — empty only under --by OWNER_TOKEN, which makes
               the statement conjectured (L4 Open 1)
  terms        optional; term ids that already exist in this store
  origin       optional free text; the door appends its own line to it
  statement_author
               optional; OWNER_TOKEN when Owner wrote the sentence, "llm" when a
               model proposed it, OWNER_TOKEN+llm for Owner's draft completed by
               the model.  Left out, the door writes "llm" under --by agent and
               OWNER_TOKEN under --by OWNER_TOKEN .
  derived_from optional; the statements this one was derived from, in the
               order the derivation reads — at least two of them, or one where
               the record also carries a Beleg, because the passage is then a
               premise beside the statement.  A record that carries them may
               have no Beleg at all: its evidence IS those statements.  Every
               target must be in the store and in the discussable set.
  derivation   required with derived_from; one or two sentences in Owner's words
               saying how the conclusion follows.
  supports     optional; statements of this store that support this one,
               written as links of type supports.  Every target must be in the
               store and in the discussable set.  Under --by OWNER_TOKEN they count as
               evidence: a record with supports and no Beleg enters attested,
               not conjectured.
  label, proposed, assessment, similar
               optional; what a list carries for the Werkbank (door/lists.py).
               The door checks their shape and ignores them at entry.

For a derived statement, `derived_from` names every statement premise used in
the step, including synonym, bridge, and inference-rule statements.  A
substantive intermediate conclusion is its own statement and is named again
where a later conclusion uses it.  `derivation` explains this one step.  The
door checks the references and that the explanation is non-empty; whether the
named premises logically suffice remains Owner's judgment.

A DERIVED statement .  A sentence Owner formulates that follows
from statements already in the store, possibly together with a rule statement
also in the store.  It carries no Beleg passage of its own, so `belege` may be
empty; the ids in `derived_from` are its evidence and are written onto it as
`statement_links` of type derived_from, in the given order.  It enters
ATTESTED under --by OWNER_TOKEN — human-authored — and the
Beleg-less-Owner-statement-is-conjectured rule does not touch it; under --by
agent it enters proposed, as everything from an agent does.  Its
`no_support_found` is false: no Beleg search is open on it.  A derived
statement does not copy a premise's Beleg; read that Beleg through the premise
id instead.  A separate Beleg belonging to the conclusion itself is allowed.

A Beleg is one of two shapes, never a mixture of them :

  a passage    doc_id, text_start, text_end, quote — a span of the document's
               text layer.  The quote must be the document's own bytes at
               those offsets.  cite() marks such a locator exact; a passage it
               finds at the offsets but not byte for byte comes back
               exact=false and is refused — a span is bytes from the document
               or it is not a span.  A flattened line break is enough to fail
               this, and that is the point: it is how a summary once passed
               for a passage.
  a table cell doc_id, table (the index tables() enumerates the table under),
               row and column (the headers table() takes), value (the cell's
               value as table() returned it).  It is verified by asking
               table() for that one cell and comparing the value byte for
               byte; a table value is referenced by its selector, never by
               flattened row text (L2).

  both shapes  printed_pages is optional and is taken from the Belegwerk when
               it is not given; work is optional and is derived from
               papers(doc_ids=[doc_id]) when it is not given, and kept exactly
               as written when it is.  Nothing else is allowed: `verified` and
               `badges` are written by the door, never by the caller, and a
               Beleg typed by hand instead of copied is exactly what L4
               forbids.

What the door adds to a record it writes: the id, the status, the composition,
`no_support_found`, `merge_candidate`, `confidence` (null — a proposer's
confidence is not part of this contract), the work where the ingestion left it
out, the `verified` block and any badge on each Beleg, and one line of origin
naming the act, the run's trace and the input file.


A harvest is a note — the note form
-----------------------------------

`ingest` takes either a .jsonl file or a Markdown note (.md).  ONE FILE, prose
for Owner, one block for the door: the thread's prose, and inside it exactly one
fenced code block tagged jsonl whose lines are records in the format above.
The door reads that block and nothing else — the prose is never read, never
parsed, never stored.  Zero blocks or two are a refusal, because which of two
blocks a harvest meant is not a thing to guess.

A note that lies in the waiting room (`<store>/waiting/`, L6) and is ingested
with --write is moved to `<store>/harvested/` afterwards and gets one line at
its end saying when it was ingested, which ids it became, under which trace
and in which commit.  So the note stays as the record of its own harvest and
the waiting room holds only what still waits.  A dry run and a refusal move
nothing.


Ingest from a list — Owner's say-so, shaped at the Werkbank
--------------------------------------------------------

With --answers the input is a LIST (door/lists.py): a note in the waiting room
whose every record carries a label.  The door reads the list's answers file,
the latest answer per label, and ingests exactly the drafts Owner marked to enter,
each with the Belege he marked and his marked similar statements as supports
links, as his sentences, attested, whoever drafted them (L2, L4).  His note
goes onto his ruling.  The rest stays in the list.  After the write, a line
below the list's block names what entered, the answers file moves to
`<store>/harvested/` under the act's time, and the list follows it, with its
Fassungen file, only when every draft has entered.  A say-so is Owner's:
--answers takes --by OWNER_TOKEN.  Each draft enters in its latest Fassung
(door/waiting_wordings.py) and its origin names that Fassung; a draft whose
mark to enter lapsed after an agent's later Fassung stays out.  The list is
read under the waiting room's lock, in the dry run and again at the write;
the dry run prints the list's state, and --write takes it as --expected-state
and refuses when the list changed in between.  The Werkbank's Kontrollblick
performs the same act in-process on Owner's click (enter_list).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import domains, lists, profile
from . import store as store_module
from .store import (
    RULING_COLUMNS,
    SITTING_COLUMNS,
    Store,
    StoreError,
    candidate_home_files,
    dump_jsonl,
    id_sort_key,
    write_atomic,
)

# The contract, as data: the report prints these lists when it refuses a key,
# so the message and the docstring above can never drift apart.
RECORD_KEYS = (
    "text",
    "text_lang",
    "kind",
    "belege",
    "terms",
    "origin",
    "statement_author",
    "derived_from",
    "derivation",
    "supports",
) + lists.LIST_KEYS + lists.LIST_OPTIONAL_KEYS

# A derivation follows from more than one premise; one statement restated is
# not a derivation.  Where the record carries a Beleg of its own, that passage
# is a premise too, so one named statement beside it is a derivation.
DERIVED_FROM_MINIMUM = 2
DERIVED_FROM_MINIMUM_WITH_BELEG = 1

# The two Beleg shapes.  A Beleg is one of them, whole: the keys that decide
# which it is are the MARKS below, and a Beleg carrying marks of both is
# refused rather than read as either.  `printed_pages` and `work` belong to
# both and are optional in both — the door fills them from the Belegwerk.
PASSAGE_KEYS = ("doc_id", "text_start", "text_end", "quote", "printed_pages", "work")
PASSAGE_REQUIRED = ("doc_id", "text_start", "text_end", "quote")
PASSAGE_MARKS = ("text_start", "text_end", "quote")

TABLE_KEYS = ("doc_id", "table", "row", "column", "value", "printed_pages", "work")
TABLE_REQUIRED = ("doc_id", "table", "row", "column", "value")
TABLE_MARKS = ("table", "row", "column", "value")

# The shape decides which keys are checked and, later, which are written: a
# Beleg goes onto the record in its own shape's key order and in no other.
SHAPE_KEYS = {"passage": PASSAGE_KEYS, "table": TABLE_KEYS}

# Who wrote the sentence as it stands (schema.json vocab statement_author):
# the owner, the model, or the owner's draft completed by the model.  The
# owner's token is the profile's person.owner_token.
OWNER = store_module.owner_token


def statement_authors() -> tuple:
    owner = OWNER()
    return (owner, "llm", f"{owner}+llm")


SHAPE_REQUIRED = {"passage": PASSAGE_REQUIRED, "table": TABLE_REQUIRED}

# L4 rule 6 and the "Never" list: an agent writes proposed and nothing else;
# Owner's own entry is attested, or conjectured where he has no Beleg.
STATUS_BY_HAND = {"agent": "proposed", "owner": "attested"}
CONJECTURED = "conjectured"

# --status: the one status Owner may ask for instead of the one his hand gives.
# `--by OWNER_TOKEN --status proposed` enters his statement proposed, entered by him,
# with no ruling row: it waits for his ruling like any proposed statement.
# Under --by agent there is nothing to ask for (an agent writes proposed and
# nothing else, L4), so the option is refused there rather than ignored.
PROPOSED = "proposed"
STATUS_CHOICES = (PROPOSED,)

# The link a statement Owner marked as similar is written as (schema.json's
# statement_link_type): information, like every link; nothing executes on it.
SUPPORTS = "supports"

# --answers without a path: the answers file beside the list (door/lists.py).
ANSWERS_BESIDE = "beside"

ID_PREFIX = "S"
ID_PATTERN = re.compile(r"^S-([1-9][0-9]*)$")


# --- small shared things ----------------------------------------------------


def now() -> datetime:
    """This moment, in UTC.  One call per act, so an act carries one time."""
    return datetime.now(timezone.utc)


def stamp(moment: datetime) -> str:
    """UTC ISO-8601, the shape the annotator's rulings already carry."""
    return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")


def normalise_text(text: str) -> str:
    """Whitespace-normalised, otherwise exact — the duplicate key.

    Two records worded the same but broken differently across lines are the
    same statement; two records differing in a single letter are not.  Nothing
    else is folded: casing carries meaning in German, and the store preserves
    wording verbatim (hard rule 6).
    """
    return " ".join((text or "").split())


def sanitise_label(raw: str) -> str:
    """A file-name label: lower case, [a-z0-9_-], runs collapsed."""
    label = re.sub(r"[^a-z0-9_-]+", "-", (raw or "").casefold()).strip("-_")
    return re.sub(r"-{2,}", "-", label)


def spans_of(beleg: dict) -> tuple:
    """A Beleg's identity: the document and what in it the Beleg points at.

    Two records resting on the same evidence are the same evidence, which is
    how a re-found statement is recognised as a merge rather than a new one.
    For a passage that is the byte offsets; for a table cell it is the table's
    index and the row and column the cell was asked for by, because those are
    what fetch it again.
    """
    if shape_of(beleg) == "table":
        return (
            beleg.get("doc_id"),
            "table",
            beleg.get("table"),
            beleg.get("row"),
            beleg.get("column"),
        )
    return (beleg.get("doc_id"), beleg.get("text_start"), beleg.get("text_end"))


def shape_of(beleg) -> str | None:
    """"passage", "table", or None where the Beleg is neither or both.

    Decided by which marks the Beleg carries, not by which keys are missing:
    a passage that forgot its quote is still a passage and is told so, and a
    Beleg carrying marks of both shapes is None — a mixture is refused rather
    than read as whichever shape looks fuller.
    """
    if not isinstance(beleg, dict):
        return None
    passage = any(key in beleg for key in PASSAGE_MARKS)
    table = any(key in beleg for key in TABLE_MARKS)
    if passage and table:
        return None
    if passage:
        return "passage"
    if table:
        return "table"
    return None


def load_kinds(root: Path) -> list[str]:
    """The kind vocabulary, from schema.json — the only schema authority."""
    path = Path(root) / "schema.json"
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
        values = schema["record_types"]["statement"]["vocab"]["kind"]["values"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise StoreError(f"{path}: no statement kind vocabulary ({error})") from error
    return [value for value in values if isinstance(value, str)]


# --- reading the input ------------------------------------------------------


# A harvest is a note: prose for Owner, one fenced block for the door.  The fence
# is Markdown's own — three or more backticks or tildes, up to three spaces of
# indent — and the info string that makes a block the door's is `jsonl`.
NOTE_SUFFIX = ".md"
BLOCK_TAG = "jsonl"
FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})[ \t]*([^`\s]*)[ \t]*$")


def jsonl_blocks(text: str) -> tuple[list, list[int]]:
    """Every ```jsonl block of a note: [(line number, line)] per block.

    Every fence is tracked, not only the tagged ones, so a ```jsonl line that
    stands INSIDE another block is prose like the rest of it and opens
    nothing.  The line numbers are the note's own: a refusal names the line Owner
    can go to in the note he wrote.
    """
    blocks, opens = [], []
    fence = None
    body: list = []
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if fence is None:
            if match:
                fence = (match.group(1), match.group(2).casefold(), number)
                body = []
            continue
        marker, tag, opened = fence
        closing = match and not match.group(2) and match.group(1)[0] == marker[0] and len(
            match.group(1)
        ) >= len(marker)
        if closing:
            if tag == BLOCK_TAG:
                blocks.append(body)
                opens.append(opened)
            fence = None
            continue
        body.append((number, line))
    if fence is not None:
        raise StoreError(
            f"a ```{fence[1] or 'plain'} block opened on line {fence[2]} and is never "
            "closed — the door cannot tell where the records end"
        )
    return blocks, opens


def block_of_note(path: Path) -> list:
    """The one ```jsonl block of a harvest note: [(line number, line)].

    One file, prose for Owner, one block for the door.  Zero blocks or two are a
    refusal: which of two blocks a harvest meant is not a thing to guess, and
    a note without one carries no records at all.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise StoreError(f"cannot read the harvest note: {error}") from error
    blocks, opens = jsonl_blocks(text)
    if not blocks:
        raise StoreError(
            f"{path.name}: no ```{BLOCK_TAG} block. A harvest note is one file: the "
            "thread's prose for Owner and exactly one fenced block tagged jsonl for the "
            "door. The door reads the block and never the prose."
        )
    if len(blocks) > 1:
        where = ", ".join(str(number) for number in opens)
        raise StoreError(
            f"{path.name}: {len(blocks)} ```{BLOCK_TAG} blocks (opened on lines {where}) "
            "— a harvest note carries exactly one, and which of two a harvest meant is "
            "not a thing to guess. Join them into one block."
        )
    return blocks[0]


def numbered_lines(path: Path) -> list:
    """The lines the door reads as records: a note's block, or the whole file.

    The one place that knows the two input forms.  Either way it hands on
    (line number, line) with the line numbers of the file on disk, so every
    refusal names a line Owner can go to.
    """
    path = Path(path)
    if path.suffix.casefold() == NOTE_SUFFIX:
        return block_of_note(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise StoreError(f"cannot read the ingestion file: {error}") from error
    return list(enumerate(text.splitlines(), 1))


def read_ingestion_file(path: Path) -> tuple[list[tuple[int, dict]], list[str]]:
    """(line number, record) for every line, plus a refusal per broken line."""
    path = Path(path)
    rows: list[tuple[int, dict]] = []
    refusals: list[str] = []
    for number, line in numbered_lines(path):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            refusals.append(f"line {number}: not JSON ({error})")
            continue
        if not isinstance(record, dict):
            refusals.append(f"line {number}: not an object — one record per line")
            continue
        rows.append((number, record))
    if not rows and not refusals:
        raise StoreError(f"{path.name}: no records — an ingestion of nothing is not an act")
    return rows, refusals


# --- the format, checked before anything is fetched -------------------------


def whole_number(value) -> bool:
    """A whole number, and not a boolean wearing one's clothes."""
    return isinstance(value, int) and not isinstance(value, bool)


def check_beleg(beleg, line: int, position: int, where: str | None = None) -> list[str]:
    """Every refusal this Beleg earns on its shape alone, named at once.

    Which of the two shapes it is, the keys that shape may carry, the ones it
    must, and the types: a passage is a document id with byte offsets and a
    quote, a table cell is a document id with a table index and the row and
    column headers of one cell.  Whether the bytes or the cell are really
    there is the Belegwerk's answer, not this one — this runs before anything
    is fetched.

    `where` names the place a refusal points at.  An ingestion says "line N,
    Beleg P", because one line carries a statement with several Belege; a
    caller whose file is one Beleg per line passes its own wording instead, so
    two reports of the same check do not speak different dialects.
    """
    where = where or f"line {line}, Beleg {position}"
    if not isinstance(beleg, dict):
        return [f"{where}: not an object"]
    shape = shape_of(beleg)
    if shape is None:
        passage = any(key in beleg for key in PASSAGE_MARKS)
        table = any(key in beleg for key in TABLE_MARKS)
        if passage and table:
            return [
                f"{where}: mixes the two Beleg shapes — a passage carries "
                + ", ".join(PASSAGE_KEYS)
                + "; a table cell carries "
                + ", ".join(TABLE_KEYS)
                + ". One Beleg is one of them, whole."
            ]
        return [
            f"{where}: neither shape — a passage carries "
            + ", ".join(PASSAGE_KEYS)
            + "; a table cell carries "
            + ", ".join(TABLE_KEYS)
        ]

    keys = SHAPE_KEYS[shape]
    out = []
    for key in beleg:
        if key not in keys:
            out.append(
                f"{where}: unknown key {key!r} — a {shape} Beleg carries " + ", ".join(keys)
            )
    for key in SHAPE_REQUIRED[shape]:
        if beleg.get(key) in (None, "", []):
            out.append(f"{where}: missing {key!r} ({shape} Beleg)")
    if "doc_id" in beleg and not isinstance(beleg.get("doc_id"), str):
        out.append(f"{where}: doc_id must be the Belegwerk's document id, as text")

    if shape == "passage":
        for key in ("text_start", "text_end"):
            value = beleg.get(key)
            if value is not None and not whole_number(value):
                out.append(
                    f"{where}: {key} must be a whole number of bytes into the document"
                )
        start, end = beleg.get("text_start"), beleg.get("text_end")
        if whole_number(start) and whole_number(end) and end <= start:
            out.append(f"{where}: text_end {end} is not after text_start {start}")
        if "quote" in beleg and not isinstance(beleg.get("quote"), str):
            out.append(f"{where}: quote must be the passage's exact wording, as text")
    else:
        if "table" in beleg and not whole_number(beleg.get("table")):
            out.append(
                f"{where}: table must be the index tables() enumerates the table under, "
                "as a whole number"
            )
        for key in ("row", "column"):
            if key in beleg and not isinstance(beleg.get(key), str):
                out.append(f"{where}: {key} must be the header table() takes, as text")
        if "value" in beleg and not isinstance(beleg.get("value"), str):
            out.append(f"{where}: value must be the cell as table() returned it, as text")

    pages = beleg.get("printed_pages")
    if pages is not None:
        if not isinstance(pages, list) or not all(isinstance(p, (str, int)) for p in pages):
            out.append(f"{where}: printed_pages must be a list of printed folios")
    if "work" in beleg and not isinstance(beleg.get("work"), str):
        out.append(f"{where}: work must be free text naming the work")
    return out


def check_derived_from(record: dict, line: int, store: Store) -> list[str]:
    """Every refusal the derivation half of a record earns, named at once.

    A derived statement is a sentence that follows from statements already in
    the store, and where the record carries a Beleg of its own, from that
    passage too.  What the door checks here is only that: the ids are ids,
    there are enough premises — two statements on their own, one beside a
    Beleg — each one is in the store and in the discussable set, none is named
    twice, and none is the sentence itself.  WHETHER the conclusion follows
    is nobody's check but Owner's — the links are information, like every other
    statement link (schema.json).
    """
    out = []
    targets = record.get("derived_from")
    derivation = record.get("derivation")

    if targets is not None and (not isinstance(derivation, str) or not derivation.strip()):
        out.append(
            f"line {line}: derived_from requires derivation — say briefly how the "
            "conclusion follows from its named premises"
        )
    if derivation is not None:
        if not isinstance(derivation, str) or not derivation.strip():
            out.append(
                f"line {line}: derivation must be free text saying how the conclusion "
                "follows"
            )
        if targets is None:
            out.append(
                f"line {line}: derivation without derived_from — a derivation is how "
                "the conclusion follows from named statements, and this record names "
                "none"
            )

    if targets is None:
        return out
    if not isinstance(targets, list) or not all(
        isinstance(target, str) and target.strip() for target in targets
    ):
        return out + [
            f"line {line}: derived_from must be a list of statement ids, in the order "
            "the derivation reads"
        ]
    belege = record.get("belege")
    carries_beleg = isinstance(belege, list) and bool(belege)
    minimum = DERIVED_FROM_MINIMUM_WITH_BELEG if carries_beleg else DERIVED_FROM_MINIMUM
    if len(targets) < minimum:
        out.append(
            f"line {line}: derived_from names {len(targets)} statement — a derivation "
            f"follows from at least {DERIVED_FROM_MINIMUM} statements of this store, "
            f"or from {DERIVED_FROM_MINIMUM_WITH_BELEG} beside a Beleg of its own"
        )

    text = record.get("text")
    own = normalise_text(text) if isinstance(text, str) else None
    seen: set = set()
    for target in targets:
        if target in seen:
            out.append(
                f"line {line}: derived_from names {target!r} twice — a premise is named "
                "once, in the place the derivation reads it"
            )
            continue
        seen.add(target)
        statement = store.by_id.get(target)
        if statement is None:
            out.append(
                f"line {line}: derived_from names {target!r}, which is no statement of "
                "this store — a derivation rests on statements that are already in it"
            )
            continue
        if not statement.discussable:
            out.append(
                f"line {line}: derived_from names {target}, whose status is "
                f"{statement.status!r} — parked and rejected statements are kept but "
                "out of the discussable set, and nothing is derived from them"
            )
            continue
        if own is not None and normalise_text(statement.text) == own:
            out.append(
                f"line {line}: derived_from names {target}, which carries this very "
                "sentence — a statement is not derived from itself"
            )
    return out


def check_supports(record: dict, line: int, store: Store) -> list[str]:
    """Every refusal the supports half of a record earns, named at once.

    A supports link says another statement of the store bears this one out;
    it is information like every statement link (schema.json).  The door
    checks that each id is a statement of the store in the discussable set,
    named once, not the sentence itself and not a premise already.
    """
    targets = record.get("supports")
    if targets is None:
        return []
    if not isinstance(targets, list) or not all(
        isinstance(target, str) and target.strip() for target in targets
    ):
        return [f"line {line}: supports must be a list of statement ids"]
    out = []
    premises = set(record.get("derived_from") or []) if isinstance(
        record.get("derived_from"), list
    ) else set()
    text = record.get("text")
    own = normalise_text(text) if isinstance(text, str) else None
    seen: set = set()
    for target in targets:
        if target in seen:
            out.append(f"line {line}: supports names {target!r} twice")
            continue
        seen.add(target)
        if target in premises:
            out.append(
                f"line {line}: supports names {target}, which derived_from names "
                "already — a statement is a premise or a support, not both"
            )
            continue
        statement = store.by_id.get(target)
        if statement is None:
            out.append(
                f"line {line}: supports names {target!r}, which is no statement of "
                "this store"
            )
            continue
        if not statement.discussable:
            out.append(
                f"line {line}: supports names {target}, whose status is "
                f"{statement.status!r} — parked and rejected statements are out of "
                "the discussable set and support nothing"
            )
            continue
        if own is not None and normalise_text(statement.text) == own:
            out.append(
                f"line {line}: supports names {target}, which carries this very "
                "sentence"
            )
    return out


def check_record(record: dict, line: int, by: str, store: Store, kinds: list[str]) -> list[str]:
    """Every refusal this record earns, named at once."""
    out = []
    for key in record:
        if key not in RECORD_KEYS:
            out.append(
                f"line {line}: unknown key {key!r} — the ingestion format is "
                + ", ".join(RECORD_KEYS)
            )
    text = record.get("text")
    if not isinstance(text, str) or not text.strip():
        out.append(f"line {line}: missing text — a statement is its sentence")
    lang = record.get("text_lang", "de")
    if lang is None:
        lang = "de"  # schema.json: absent = German, and null says absent
    if lang not in ("de", "en"):
        out.append(f"line {line}: text_lang {lang!r} is neither 'de' nor 'en'")
    kind = record.get("kind")
    if kind is not None and kind not in kinds:
        out.append(
            f"line {line}: kind {kind!r} not in the vocabulary: " + ", ".join(kinds)
            if kinds
            else f"line {line}: kind {kind!r} — this store keeps no kind; a statement "
            "is its wording and its Belege"
        )
    derived = record.get("derived_from")
    if (derived is not None or record.get("derivation") is not None) and (
        domains.of_store(store.root) == domains.LEGAL
    ):
        out.append(
            f"line {line}: derived_from/derivation — this store keeps no derived "
            "statements; another statement of the store is a Beleg through supports"
        )
    out += check_derived_from(record, line, store)
    out += check_supports(record, line, store)
    out += lists.check_list_fields(record, line)
    belege = record.get("belege")
    if belege is None:
        belege = []
    if not isinstance(belege, list):
        out.append(f"line {line}: belege must be a list")
        belege = []
    for position, beleg in enumerate(belege, 1):
        out += check_beleg(beleg, line, position)
    if not belege and by != OWNER() and not derived:
        out.append(
            f"line {line}: no Beleg — an agent brings a sentence and its Belege "
            f"(only --by {OWNER()} may enter a statement without one, and it enters "
            "conjectured; a derived statement is the other case, and it names "
            "the statements it follows from in derived_from)"
        )
    terms = record.get("terms")
    if terms is not None:
        if not isinstance(terms, list) or not all(isinstance(t, str) for t in terms):
            out.append(f"line {line}: terms must be a list of term ids")
        else:
            for term in terms:
                if term not in store.terms:
                    out.append(
                        f"line {line}: term {term!r} is in no term index of this store — "
                        "a term is proposed as a term, not invented inside a statement"
                    )
    origin = record.get("origin")
    if origin is not None and not isinstance(origin, str):
        out.append(f"line {line}: origin must be free text")
    author = record.get("statement_author")
    if author is not None and author not in statement_authors():
        out.append(
            f"line {line}: statement_author {author!r} is none of "
            + ", ".join(repr(value) for value in statement_authors())
        )
    return out


# --- the Belegwerk ----------------------------------------------------------


def live_door():
    """The script client for the Belegwerk's door on loopback."""
    system = str(Path(__file__).resolve().parents[1])
    if system not in sys.path:
        sys.path.insert(0, system)
    from belegwerk_client import Door  # noqa: E402  (loopback client, kept out of import time)

    return Door(None)


def open_belegwerk(door=None) -> tuple[object, str]:
    """The door and the run's trace id, taken from one instructions() call.

    Every call of an ingestion carries the same trace, so the Belegwerk's
    register shows the whole act as one piece of work, and the trace is
    written onto every Beleg the run verifies.
    """
    if door is None:
        try:
            door = live_door()
        except Exception as error:  # the Belegwerk is not running, or refuses
            raise StoreError(
                f"the Belegwerk did not answer ({error}). Every Beleg is re-verified "
                "before entry, so an ingestion cannot proceed without it."
            ) from error
    try:
        answer = door.call("instructions")
    except Exception as error:
        raise StoreError(f"the Belegwerk refused instructions(): {error}") from error
    trace = answer.get("trace_id") if isinstance(answer, dict) else None
    if not isinstance(trace, str) or not trace:
        raise StoreError("the Belegwerk's instructions() carried no trace_id")
    return door, trace


def empty_report(beleg: dict, shape: str) -> dict:
    """What a Beleg's verification says before anything has been asked.

    One shape of answer for both shapes of Beleg: the selector it was asked
    by, whether it verified, and what the Belegwerk said about it.  The keys
    of the other shape stay None, so the report can be rendered and written to
    JSON without asking which kind it was first.
    """
    return {
        "shape": shape,
        "doc_id": beleg.get("doc_id"),
        "text_start": beleg.get("text_start"),
        "text_end": beleg.get("text_end"),
        "table": beleg.get("table"),
        "row": beleg.get("row"),
        "column": beleg.get("column"),
        "value": beleg.get("value"),
        "verified": False,
        "reason": None,
        "printed_pages": None,
        "route": None,
        "citation": None,
        "work": beleg.get("work"),
        "badges": [],
        "block": None,
    }


def verified_block(trace: str, moment: datetime, source: dict, route) -> dict:
    """The verification block that goes onto a Beleg the Belegwerk confirmed."""
    return {
        "ts": stamp(moment),
        "trace_id": trace,
        "pdf_sha256": source.get("pdf_sha256"),
        "route": route,
    }


def pages_disagree(report: dict, stated, theirs: list) -> bool:
    """True where the Beleg states printed pages and the Belegwerk says others.

    The same rule for both shapes: a Beleg that states a folio and gets
    another one back is pointing at a different place than it says, and that
    is refused rather than corrected.
    """
    if stated is None:
        return False
    mine = [str(page) for page in stated]
    if mine == theirs:
        return False
    report["reason"] = (
        f"printed pages disagree: the Beleg says {mine or '[]'}, "
        f"the Belegwerk says {theirs or '[]'}"
    )
    report["printed_pages"] = theirs
    return True


def verify_table_beleg(door, trace: str, beleg: dict, moment: datetime) -> dict:
    """Re-verify one table Beleg through table() and say what came back.

    Verified means all of it: table() answers for that document and index, the
    row and column select exactly ONE cell, and that cell's value is byte for
    byte the value the Beleg recorded.  The row and column are the headers the
    Beleg was written with and are kept as written: the Belegwerk matches a
    header loosely, so a short one may select the cell — but a short one that
    selects two cells selects none, because "exactly one" is the test.
    """
    report = empty_report(beleg, "table")
    try:
        answer = door.call(
            "table",
            doc_id=beleg["doc_id"],
            index=beleg["table"],
            row=beleg["row"],
            column=beleg["column"],
            trace_id=trace,
        )
    except Exception as error:
        report["reason"] = f"the Belegwerk refused the call: {error}"
        return report
    if not isinstance(answer, dict):
        report["reason"] = "the Belegwerk answered with something other than a record"
        return report

    cells = [cell for cell in (answer.get("cells") or []) if isinstance(cell, dict)]
    if len(cells) != 1:
        rows = answer.get("row_headers") or []
        columns = answer.get("column_headers") or []
        report["reason"] = (
            f"row {beleg['row']!r} and column {beleg['column']!r} select {len(cells)} "
            f"cells in table {beleg['table']} of {beleg['doc_id']}, and a Beleg is one "
            f"cell. The table's rows are {rows or 'none'}; its columns are "
            f"{columns or 'none'}."
        )
        return report
    cell = cells[0]

    value = cell.get("value")
    if value != beleg["value"]:
        # The same near-miss the passage shape has: the cell IS there, and what
        # stands in it is not what the Beleg recorded.  A value is the cell's
        # own characters or it is not the cell.
        report["reason"] = (
            "the cell is not the recorded value\n"
            f"      in the table: {str(value)[:160]!r}\n"
            f"      on the Beleg: {str(beleg['value'])[:160]!r}"
        )
        return report

    theirs = [str(page) for page in (cell.get("printed_pages") or []) if page is not None]
    if not theirs:
        theirs = [str(page) for page in (answer.get("printed_pages") or []) if page is not None]
    if pages_disagree(report, beleg.get("printed_pages"), theirs):
        return report

    source = answer.get("source") if isinstance(answer.get("source"), dict) else {}
    route = answer.get("route") or source.get("route")
    report["verified"] = True
    report["printed_pages"] = theirs
    report["route"] = route
    report["citation"] = answer.get("caption") or answer.get("label")
    # By material, not by ugliness (the public system-description pages): the ocr badge for the route the
    # text came by, and `table` for what this Beleg is — a value read out of a
    # table, not a sentence read out of running text.
    report["badges"] = ["table"] + (["ocr"] if route == "ocr" else [])
    report["block"] = verified_block(trace, moment, source, route)
    return report


def verify_beleg(door, trace: str, beleg: dict, moment: datetime) -> dict:
    """Re-verify one Beleg and say what came back — by its shape.

    A passage goes to cite(), a table cell to table().  Either way an old
    locator is never trusted and a self-reported flag is never enough (L4, L5).
    """
    if shape_of(beleg) == "table":
        return verify_table_beleg(door, trace, beleg, moment)
    return verify_passage_beleg(door, trace, beleg, moment)


def verify_passage_beleg(door, trace: str, beleg: dict, moment: datetime) -> dict:
    """Re-verify one passage Beleg through cite() and say what came back.

    Verified means all of it: the quote was found, the Belegwerk calls the
    result verified, and exactly one locator is exact at the offsets the Beleg
    gives.  A self-reported flag is not enough anywhere in this loop, and an
    old locator is never trusted (L4, L5).
    """
    report = empty_report(beleg, "passage")
    try:
        answer = door.call(
            "cite",
            doc_id=beleg["doc_id"],
            quote=beleg["quote"],
            expected_start=beleg["text_start"],
            expected_end=beleg["text_end"],
            trace_id=trace,
        )
    except Exception as error:
        report["reason"] = f"the Belegwerk refused the call: {error}"
        return report
    if not isinstance(answer, dict):
        report["reason"] = "the Belegwerk answered with something other than a record"
        return report

    status = answer.get("status")
    if not answer.get("found"):
        detail = answer.get("occurrence_mismatch") or answer.get("error") or ""
        report["reason"] = f"not found in the document (status {status!r})" + (
            f": {detail}" if detail else ""
        )
        return report
    if status != "verified":
        report["reason"] = f"the Belegwerk did not call it verified (status {status!r})"
        return report

    locators = [loc for loc in (answer.get("locators") or []) if isinstance(loc, dict)]
    exact = [
        loc
        for loc in locators
        if loc.get("exact") is True
        and loc.get("text_start") == beleg["text_start"]
        and loc.get("text_end") == beleg["text_end"]
    ]
    if len(exact) != 1:
        # The common near-miss: the passage IS at the given offsets, but the
        # recorded quote is not the document's bytes.  A span is bytes from the
        # document or it is not a span (the public system-description pages), so this is refused, and the
        # message says which of the two things went wrong.
        at_offsets = [
            loc
            for loc in locators
            if loc.get("text_start") == beleg["text_start"]
            and loc.get("text_end") == beleg["text_end"]
        ]
        if at_offsets and len(exact) == 0:
            report["reason"] = (
                f"the Belegwerk finds the passage at [{beleg['text_start']}, "
                f"{beleg['text_end']}) but reports exact=false: the recorded quote is not "
                "byte-identical to the document there. Read the range and copy the "
                "document's own bytes into the quote."
            )
            return report
        found = [
            f"[{loc.get('text_start')}, {loc.get('text_end')}) exact={loc.get('exact')}"
            for loc in locators
        ] or ["none"]
        report["reason"] = (
            f"no single exact locator at [{beleg['text_start']}, {beleg['text_end']}) — "
            "the Belegwerk reports " + "; ".join(found)
        )
        return report
    locator = exact[0]

    theirs = [str(page) for page in (locator.get("printed_pages") or []) if page is not None]
    if pages_disagree(report, beleg.get("printed_pages"), theirs):
        return report
    source = answer.get("source") if isinstance(answer.get("source"), dict) else {}
    route = answer.get("route") or source.get("route")

    report["verified"] = True
    report["printed_pages"] = theirs
    report["route"] = route
    report["citation"] = answer.get("citation")
    # Badges by material, not by ugliness (the public system-description pages): every OCR-route Beleg
    # carries `ocr`, not only the ones that look broken.
    report["badges"] = ["ocr"] if route == "ocr" else []
    report["block"] = verified_block(trace, moment, source, route)
    return report


# --- the work, derived where the ingestion left it out ----------------------
#
# As the owner ruled, `work` becomes optional.  A harvest names the document by its
# doc_id, and the Belegwerk knows what that document IS; a name typed a second
# time beside the id is one more thing that can be typed wrong.  A work the
# ingestion DOES give is kept exactly as given — the harvest may have a reason
# for its wording, and the door does not overrule it.

# Beyond three authors the list is the first name and et al., which is the
# convention Owner's own citations use.
AUTHORS_BEFORE_ET_AL = 3

# What stands where the Belegwerk knows no year.  Not an invented year and not
# an empty pair of brackets: the work is named and the gap is visible.
NO_YEAR = "o. J."


def last_names(paper: dict) -> list:
    """The authors' last names, in the order the Belegwerk lists them."""
    out = []
    for author in paper.get("authors") or []:
        if not isinstance(author, dict):
            continue
        name = (author.get("lastName") or author.get("last_name") or "").strip()
        if name:
            out.append(name)
    return out


def work_from_paper(paper: dict, domain: str = domains.RESEARCH) -> str:
    """"<Last name>[, <Last name>[ & <Last name>]] (<year>). <title>".

    The form Owner named (2026-09-02).  One author stands alone, two are joined
    by &, three by commas and a final &, and beyond three the first name
    carries et al.  Nothing here is looked up anywhere but in the Belegwerk's
    own answer about that document.

    In a legal store (door/domains.py) the work is the document's title as
    the Belegwerk names it, else its doc id: no author, no year, no stand-in.
    """
    if domain == domains.LEGAL:
        return (paper.get("title") or "").strip() or str(paper.get("doc_id") or "")
    names = last_names(paper)
    if not names:
        who = "o. V."  # ohne Verfasser: the answer names no author at all
    elif len(names) > AUTHORS_BEFORE_ET_AL:
        who = f"{names[0]} et al."
    elif len(names) == 1:
        who = names[0]
    else:
        who = ", ".join(names[:-1]) + " & " + names[-1]
    year = paper.get("year")
    title = (paper.get("title") or "").strip()
    return f"{who} ({year if year not in (None, '') else NO_YEAR}). {title}".rstrip()


def paper_of(door, trace: str | None, doc_id: str, cache: dict) -> dict | None:
    """The Belegwerk's papers() answer for one document — once per run.

    One call per doc_id however many Belege of an ingestion rest on it: the
    answer cannot change inside one act, and the register should show the run
    asking once rather than once per Beleg.  A document the Belegwerk does not
    know, or a call it refuses, caches None and the caller says so.
    """
    if doc_id in cache:
        return cache[doc_id]
    found = None
    try:
        answer = door.call("papers", doc_ids=[doc_id], trace_id=trace)
    except Exception:  # the caller turns "no answer" into the refusal
        answer = None
    if isinstance(answer, dict):
        for paper in answer.get("papers") or []:
            if isinstance(paper, dict) and paper.get("doc_id") == doc_id:
                found = paper
                break
    cache[doc_id] = found
    return found


def resolve_works(
    door, trace: str | None, entries: list, cache: dict, domain: str = domains.RESEARCH
) -> None:
    """Fill in the work of every Beleg that did not name one.

    A work the ingestion gave is kept as given.  One it left out is derived
    from the Belegwerk's answer about that document; a document the Belegwerk
    cannot name is a refusal, because a Beleg reaches Owner with the work beside
    it and an unnamed one would reach him blank.
    """
    for entry in entries:
        if entry.refusals:
            continue
        for position, report in enumerate(entry.beleg_reports, 1):
            if report.get("work"):
                continue
            doc_id = report.get("doc_id")
            paper = paper_of(door, trace, doc_id, cache) if doc_id else None
            if paper is None:
                entry.refusals.append(
                    f"line {entry.line}, Beleg {position}: no work given and the "
                    f"Belegwerk names no paper for {doc_id!r} — give work, or check "
                    "the doc_id"
                )
                continue
            report["work"] = work_from_paper(paper, domain)
            report["work_derived"] = True


# --- planning one ingestion -------------------------------------------------


@dataclass
class Entry:
    """One line of the input, and what the door would do with it."""

    line: int
    given: dict
    refusals: list = field(default_factory=list)
    beleg_reports: list = field(default_factory=list)
    statement_id: str | None = None
    status: str | None = None
    merge_candidate: dict | None = None
    merge_line: int | None = None
    same_span_of: str | None = None
    duplicate_note: str | None = None
    record: dict | None = None
    # Owner's note from the Werkbank; it goes onto his ruling, as a sitting's does.
    ruling_note: str | None = None

    @property
    def text(self) -> str:
        """The sentence as the ingestion file gave it; "" when it gave none."""
        value = self.given.get("text")
        return value if isinstance(value, str) else ""

    @property
    def written(self) -> bool:
        """True once this line has become a record the act will write."""
        return self.record is not None

    @property
    def derived_from(self) -> list:
        """The statements this line says it was derived from, in its own order."""
        value = self.given.get("derived_from")
        if not isinstance(value, list):
            return []
        return [target for target in value if isinstance(target, str)]

    @property
    def supports(self) -> list:
        """The statements this line says support it, in its own order."""
        value = self.given.get("supports")
        if not isinstance(value, list):
            return []
        return [target for target in value if isinstance(target, str)]

    @property
    def derivation(self) -> str:
        """How the derivation goes, in Owner's words; "" where the line gave none."""
        value = self.given.get("derivation")
        return value.strip() if isinstance(value, str) else ""

    @property
    def beleg_failures(self) -> list:
        """The Belege whose span the Belegwerk did not confirm.

        One of these refuses the whole ingestion: a span is bytes from the
        document or it is not a span.
        """
        return [r for r in self.beleg_reports if not r["verified"]]


def taken_ids(store: Store) -> set:
    """Every id this store has handed out, whatever it keeps them in.

    An id handed out twice is the one mistake nothing downstream repairs, so
    the question is "taken by anything", not "taken by a statement": a record
    that is not a statement — a staged term, say — still occupies its id.

    Over the files that means every record of every home file read raw, which
    is more than the loaded statements.  An underscore file is a derived draw
    pool and no home; its copies would push the counter past ids nobody holds.

    Over the database it means the statements table and the terms table, which
    is the same set: the staged terms went in as terms.  (The terms table also
    holds the index's own T-ids, which no S-<n> can collide with.)
    """
    if store_module.choose_backend(store.root) == "dolt":
        return set(store.by_id) | set(store.terms)
    out = set()
    for path in candidate_home_files(store.root):
        for record in store_module.read_jsonl(path):
            if isinstance(record, dict) and isinstance(record.get("id"), str):
                out.add(record["id"])
    return out


def next_ids(store: Store, count: int) -> list[str]:
    """S-<n>, n one past the largest id this store has handed out.

    The id carries no semantics (schema.json), so nothing but "not taken yet"
    decides it.
    """
    taken = taken_ids(store)
    highest = 0
    for record_id in taken:
        match = ID_PATTERN.match(record_id)
        if match:
            highest = max(highest, int(match.group(1)))
    out = []
    number = highest
    while len(out) < count:
        number += 1
        candidate = f"{ID_PREFIX}-{number}"
        if candidate in taken:  # cannot happen after the scan; checked anyway
            continue
        out.append(candidate)
    return out


def door_origin(given: str | None, moment: datetime, by: str, trace: str | None, source: str) -> str:
    """The given origin plus one line naming this act."""
    line = f"door ingest {stamp(moment)}, by {by}"
    if trace:
        line += f", trace {trace}"
    line += f", from {source}"
    if isinstance(given, str) and given.strip():
        return f"{given.strip()}; {line}"
    return line


def build_record(
    entry: Entry,
    statement_id: str,
    status: str,
    by: str,
    moment: datetime,
    trace: str | None,
    source_name: str,
) -> dict:
    """The record as it goes onto disk.

    The keys inbox_H9 uses where they apply, and nothing invented beside them.
    `kind` is written only when the ingestion gave one: the vocabulary has no
    null, and a record carrying kind=null would fail the checker the day it
    moves into statements.jsonl.
    """
    given = entry.given
    belege = []
    for beleg, report in zip(given.get("belege") or [], entry.beleg_reports):
        # In the shape's own key order, so a Beleg reads the same way whether
        # the ingestion gave the work and the printed pages or the door filled
        # them in.
        written = {}
        for key in SHAPE_KEYS[report["shape"]]:
            if key == "work":
                written["work"] = report["work"]
            elif key == "printed_pages":
                written["printed_pages"] = report["printed_pages"] or []
            elif key in beleg:
                written[key] = beleg[key]
        written["verified"] = report["block"]
        if report["badges"]:
            written["badges"] = list(report["badges"])
        belege.append(written)

    record = {
        "id": statement_id,
        "text": given["text"],
        "text_lang": given.get("text_lang") or "de",
    }
    if given.get("kind") is not None:
        record["kind"] = given["kind"]
    record["composition"] = "atomic"
    record["belege"] = belege
    record["terms"] = list(given.get("terms") or [])
    # A derived statement names its premises on itself, in the order the
    # derivation reads them .  The link is information and it
    # points outwards: nothing is written onto the statements it names.
    links = [
        {"type": store_module.DERIVED_FROM, "target": target}
        for target in entry.derived_from
    ] + [{"type": SUPPORTS, "target": target} for target in entry.supports]
    if links:
        record["statement_links"] = links
    if entry.derivation:
        record["derivation"] = given["derivation"]
    # no_support_found says a Beleg search is still open or came up empty
    # (schema.json).  It is true exactly when the record enters without one,
    # which under this contract is Owner's conjecture and nothing else — a derived
    # statement is NOT such a case: its evidence is the statements it follows
    # from, and no search is open on it .
    record["no_support_found"] = not belege and not entry.derived_from and not entry.supports
    record["status"] = status
    record["origin"] = door_origin(given.get("origin"), moment, by, trace, source_name)
    # Who wrote the sentence: as the ingestion says, else by who stands at the
    # door — Owner's own entry is his sentence, an agent's is the model's.
    record["statement_author"] = given.get("statement_author") or (by if by == OWNER() else "llm")
    record["merge_candidate"] = entry.merge_candidate
    record["confidence"] = None
    return record


def find_duplicates(store: Store, entries: list[Entry]) -> None:
    """Mark every re-found statement, in the store and inside the file itself.

    Duplicates are welcome and are merged, never discarded (hard rule 5).  A
    re-found wording enters as a proposed merge carrying its own Beleg (L4);
    the merge itself is Owner's ruling under a merge rubric that is not designed
    yet (L4 Open 2), so the door only records the finding.

    One case is not a merge: the same wording resting on the same spans is the
    same Beleg read twice.  It is not written — and it is reported, because a
    dropped duplicate is exactly what L4 forbids.
    """
    by_normalised: dict = {}
    for statement in sorted(store.statements, key=lambda s: id_sort_key(s.id)):
        by_normalised.setdefault(normalise_text(statement.text), []).append(statement)

    seen_in_file: dict = {}
    for entry in entries:
        if entry.refusals:
            continue
        key = normalise_text(entry.text)
        belege = entry.given.get("belege") or []
        first = seen_in_file.get(key)

        # 1. the same wording on the same spans, already in the store
        if belege:
            for candidate in by_normalised.get(key, []):
                if candidate.text != entry.text:
                    continue  # the same statement, worded slightly differently
                carried = {spans_of(b) for b in candidate.belege}
                if all(spans_of(b) in carried for b in belege):
                    entry.same_span_of = candidate.id
                    break

        # 2. the same wording on the same spans, twice inside this one file.
        # Two ids for one statement in one act is a mistake at the keyboard,
        # not a merge; the door says which two lines and refuses the file.
        if entry.same_span_of is None and first is not None and entry.text == first.text and belege:
            carried = {spans_of(b) for b in (first.given.get("belege") or [])}
            if all(spans_of(b) in carried for b in belege):
                entry.refusals.append(
                    f"line {entry.line}: repeats line {first.line} of this file word for "
                    "word and span for span — one ingestion cannot enter the same "
                    "statement twice; drop one of the two lines"
                )

        # 3. otherwise a re-found wording: a proposed merge, its own Beleg with it
        if entry.same_span_of is None and not entry.refusals:
            candidates = by_normalised.get(key, [])
            if candidates:
                target = candidates[0]
                entry.merge_candidate = {"target_id": target.id, "target_text": target.text}
                entry.duplicate_note = (
                    f"same wording as {target.id} in {target.home} (status {target.status})"
                )
            elif first is not None:
                entry.merge_candidate = {"target_id": None, "target_text": first.text}
                entry.merge_line = first.line  # resolved to an id once ids are assigned
                entry.duplicate_note = (
                    f"same wording as the record on line {first.line} of this ingestion"
                )

        if first is None:
            seen_in_file[key] = entry


def plan(
    store: Store,
    rows: list,
    by: str,
    door,
    trace: str | None,
    moment: datetime,
    source_name: str,
    kinds: list[str],
    status: str | None = None,
) -> list[Entry]:
    """Everything the ingestion would do, decided before anything is written.

    `status` is Owner's `--status proposed` (door/ingest.py, check_status): his
    own entry held for a later ruling instead of attested at entry.
    """
    entries = [Entry(line=line, given=record) for line, record in rows]
    for entry in entries:
        entry.refusals = check_record(entry.given, entry.line, by, store, kinds)
        if status == PROPOSED and not entry.refusals and not (
            entry.given.get("belege") or entry.derived_from or entry.supports
        ):
            # A proposed statement awaits a ruling on how it renders its
            # evidence; one without any is Owner's conjecture, and proposed on
            # it would say an agent brought it (L4 Open 1, the case of S-19).
            entry.refusals.append(
                f"line {entry.line}: --status proposed holds a statement for a ruling "
                "on its evidence, and this record has none (no Beleg, no derived_from, "
                "no supports) — without --status it enters conjectured"
            )

    # Verification happens for every well-formed record, even when another
    # record is already refused: the report names every failure at once, so
    # the next run is not a game of one refusal at a time.
    for entry in entries:
        if entry.refusals:
            continue
        for beleg in entry.given.get("belege") or []:
            entry.beleg_reports.append(verify_beleg(door, trace, beleg, moment))

    # And then the works: one papers() call per document of the whole run,
    # whatever the ingestion left out.
    resolve_works(door, trace, entries, {}, domains.of_store(store.root))

    find_duplicates(store, entries)

    writable = [
        entry
        for entry in entries
        if not entry.refusals and not entry.beleg_failures and entry.same_span_of is None
    ]
    ids = next_ids(store, len(writable))
    for entry, statement_id in zip(writable, ids):
        entry.statement_id = statement_id
    for entry in writable:
        # A merge inside the file could only be resolved once its target had an id.
        if entry.merge_line is not None and entry.merge_candidate is not None:
            first = next((e for e in writable if e.line == entry.merge_line), None)
            if first is not None:
                entry.merge_candidate["target_id"] = first.statement_id
    # A record cannot be derived from the id it is about to receive.  The id is
    # handed out here and nowhere earlier, so the check stands here; a target
    # that is in no statement of the store was refused already.
    for entry in writable:
        if entry.statement_id in entry.supports:
            entry.refusals.append(
                f"line {entry.line}: supports names {entry.statement_id}, which is "
                "this record's own id"
            )
        if entry.statement_id in entry.derived_from:
            entry.refusals.append(
                f"line {entry.line}: derived_from names {entry.statement_id}, which is "
                "this record's own id — a statement is not derived from itself"
            )
    writable = [entry for entry in writable if not entry.refusals]

    for entry in writable:
        # Merging is Owner's ruling under a merge rubric, so even his own re-entry
        # of an existing wording enters proposed and waits for that ruling.
        if entry.merge_candidate is not None:
            decided = PROPOSED
        elif status == PROPOSED:
            # Owner's hand, held for his later ruling: --by OWNER_TOKEN --status proposed.
            decided = PROPOSED
        elif entry.derived_from:
            # A derived statement of Owner's enters attested, Beleg or no Beleg:
            # "Human-authored statement" .  From an
            # agent it enters proposed, as everything from an agent does.
            decided = STATUS_BY_HAND["owner"] if by == OWNER() else STATUS_BY_HAND["agent"]
        elif by == OWNER():
            # Statements that support it are evidence too: a record Owner marked
            # with supporting statements and no passage is attested, not a
            # conjecture (L4, Ingest from a list).
            evidence = (entry.given.get("belege") or []) or entry.supports
            decided = STATUS_BY_HAND["owner"] if evidence else CONJECTURED
        else:
            decided = STATUS_BY_HAND["agent"]
        entry.status = decided
        entry.record = build_record(
            entry, entry.statement_id, decided, by, moment, trace, source_name
        )
    return entries


# --- writing ----------------------------------------------------------------


def target_path(root: Path, moment: datetime, label: str) -> Path:
    """inbox/ingest_<date>_<label>.jsonl — one file per ingestion.

    The folder name is historical.  The inbox is a status, not a place (L4
    rule 5), and what a record asserts is on the record.
    """
    return Path(root) / "inbox" / f"ingest_{moment.date().isoformat()}_{label}.jsonl"


def rulings_path(root: Path, moment: datetime) -> Path:
    """checks/rulings_door_<date>.jsonl — where Owner's entries are recorded.

    One file per day rather than one per ingestion, for the same reason as
    the sitting name below: his attestation at entry is a ruling he made that
    day, and a run counter would invent sittings he never sat.
    """
    return Path(root) / "checks" / f"rulings_door_{moment.date().isoformat()}.jsonl"


def ruling_line(statement_id: str, moment: datetime, note: str | None = None) -> dict:
    """The annotator's shape, so a replay of the rulings stays complete (L6).

    L6 Open 1, settled with the approval: the door writes a ruling row for
    every statement Owner enters himself, because his attestation at entry is a
    ruling and the current statuses must be recomputable from the rulings.
    """
    return {
        "id": statement_id,
        "response": "ja",
        "note": note,
        "corrected_text": None,
        "relevance_override": None,
        "ts": stamp(moment),
    }


def append_rulings(path: Path, rows: list) -> None:
    """Append-only, and still written in one step (L4: no partial apply)."""
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    write_atomic(path, existing + dump_jsonl(rows))


# --- the waiting room, and what leaves it  ------------------
#
# L6: harvested statements wait in `<store>/waiting/` for Owner's say-so, and
# "once entered, the statements leave it".  What leaves is the file: it moves
# to `<store>/harvested/` and carries one line saying what became of it, so the
# note stays as the record of its own harvest and the waiting room holds only
# what still waits.  Nothing moves on a dry run or a refusal — a room emptied
# by a rehearsal would be the worst of both.

WAITING = "waiting"
HARVESTED = "harvested"


def waiting_place(root: Path, path: Path) -> Path | None:
    """Where under `<store>/waiting/` this file lies, or None if it does not."""
    try:
        return Path(path).resolve().relative_to((Path(root) / WAITING).resolve())
    except (ValueError, OSError):
        return None


def harvested_line(
    moment: datetime, ids: list, trace: str | None, commit: dict | None
) -> str:
    """The one line a harvested note ends with: when, what, under which act."""
    ids = sorted(ids, key=id_sort_key)
    span = f"{ids[0]}–{ids[-1]}" if ids else "none"
    commit_hash = (commit or {}).get("commit_hash") or "none"
    return (
        f"ingested {stamp(moment)} · {len(ids)} statements {span} · "
        f"trace {trace or 'none'} · Dolt commit {commit_hash}"
    )


def move_to_harvested(root: Path, path: Path, line: str) -> dict:
    """Move an ingested file out of the waiting room, with its line at the end.

    Written before it is unlinked, so the file exists in one place or in both,
    never in neither.  A name already taken in `harvested/` is not overwritten:
    the act is already in the store by the time this runs, and a backup that
    could destroy a note would be worse than a note left in the wrong room.
    The line is appended to a NOTE; a JSON Lines file is moved untouched,
    because prose at the end of it would make it unreadable as records.
    """
    path = Path(path)
    where = waiting_place(root, path)
    if where is None:
        return {"moved": False, "reason": "not in the waiting room"}
    target = Path(root) / HARVESTED / where
    if target.exists():
        return {
            "moved": False,
            "reason": f"{target.relative_to(root)} is already there; "
            f"{path.name} stays in {WAITING}/",
        }
    is_note = path.suffix.casefold() == NOTE_SUFFIX
    if is_note:
        text = path.read_text(encoding="utf-8")
        if text and not text.endswith("\n"):
            text += "\n"
        write_atomic(target, text + line + "\n")
        path.unlink()
    else:
        # Byte for byte: a JSON Lines file is records, and a move must not
        # rewrite so much as a line ending in them.
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(target))
    return {
        "moved": True,
        "from": str(path),
        "to": str(target),
        "relative": str(target.relative_to(root)),
        "line": line if is_note else None,
    }


# --- Ingest from a list (L4): Owner's say-so, shaped at the Werkbank ------------


def read_say_so(root: Path, list_path: Path, args) -> dict:
    """The records Owner's answers make of a list, and every refusal on the way.

    The list must lie in the waiting room and name every draft; the answers
    are read from the file beside it unless --answers names another.  A say-so
    is Owner's, so the act runs under --by OWNER_TOKEN and under nothing else.
    """
    if args.by != OWNER():
        raise StoreError(
            "--answers is Owner's say-so on a list: the drafts he marked enter as his "
            f"(L4, Ingest from a list). Run it with --by {OWNER()}."
        )
    if OWNER() != profile.owner_token():
        raise StoreError(
            "--answers enters what the owner marked at her Werkbank, as hers; a "
            "co-author does not run it (leave --as out)"
        )
    return say_so_for(root, list_path, args.answers)


def say_so_for(root: Path, list_path: Path, answers_arg: str = ANSWERS_BESIDE) -> dict:
    """read_say_so without the command line: the list, its Fassungen, its answers."""
    list_path = Path(list_path)
    if waiting_place(root, list_path) is None:
        raise StoreError(
            f"{list_path.name} is not in the waiting room — a list waits there for "
            "Owner's say-so"
        )
    all_rows, refusals = read_ingestion_file(list_path)
    refusals = list(refusals) + lists.check_labels(all_rows)
    drafts = {r["label"]: r for _, r in all_rows if isinstance(r.get("label"), str)}
    answers_file = (
        lists.answers_path(list_path) if answers_arg == ANSWERS_BESIDE else Path(answers_arg)
    )
    if answers_arg == ANSWERS_BESIDE:
        answers, problems = lists.read_answers_for_list(list_path, drafts)
    else:
        answers, problems = lists.read_answers(answers_file, drafts)
    refusals += problems
    from .waiting_wordings import read_wordings, wordings_path

    wordings, problems = read_wordings(wordings_path(list_path), drafts)
    refusals += problems
    from .waiting_revision import read_list_changes

    changes = (read_list_changes(list_path) if list_path.suffix.lower() == ".md"
               else {"replaced": {}, "closed": {}})
    inactive = set(changes["replaced"]) | set(changes["closed"])
    active_rows = [(line, record) for line, record in all_rows if record.get("label") not in inactive]
    entered = lists.entered_labels(list_path)
    rows, notes, pairs = lists.rows_for_entry(
        active_rows, answers, entered, list_path.name, wordings
    )
    lapsed = lists.lapsed_labels(active_rows, answers, entered, wordings)
    from .waiting_wordings import current as current_wording

    selection = {
        label: current_wording(drafts[label], wordings.get(label))["wording"]
        for label, _ in pairs
    }
    from .waiting_revision import read_list_state

    list_state = read_list_state(list_path) if list_path.suffix.lower() == ".md" else None
    summary = {
        "list": list_path.name,
        "answers": str(answers_file),
        "drafts": len(drafts),
        "entered_before": sorted(entered),
        "inactive": sorted(inactive),
        "list_state": list_state,
        "mark_lapsed": lapsed,
        "to_enter": [label for label, _ in pairs],
        "marked_not_to_enter": [
            label for label, a in answers.items()
            if not a.get("enter") and label not in entered and label not in inactive
            and a.get("detached") is not True
        ],
        # Alternatives Owner detached from their block: they wait for a thread to
        # make drafts of their own with the Belege that carry them.
        "detached": [
            label for label in sorted(lists.detached_labels(answers))
            if label not in entered and label not in inactive
        ],
        "wordings": {
            label: len(lines) + 1 for label, lines in wordings.items() if lines
        },
        "without_answer": [
            label for label in drafts
            if label not in answers and label not in entered and label not in inactive
        ],
    }
    return {
        "rows": rows,
        "refusals": refusals,
        "notes": notes,
        "pairs": pairs,
        "drafts": [label for label in drafts if label not in inactive],
        "entered": entered,
        "answers_file": answers_file,
        "list_state": list_state,
        "selection": selection,
        "summary": summary,
    }


def render_say_so(summary: dict) -> list[str]:
    """What Owner's answers decide, before the records themselves."""
    def names(items: list) -> str:
        return ", ".join(items) if items else "none"
    lines = [
        f"say-so on the list {summary['list']} ({summary['drafts']} drafts), "
        f"answers from {Path(summary['answers']).name}",
        f"  to enter now      : {names(summary['to_enter'])}",
        f"  marked not to     : {names(summary['marked_not_to_enter'])}",
        f"  no answer yet     : {names(summary['without_answer'])}",
        f"  entered earlier   : {names(summary['entered_before'])}",
    ]
    if summary.get("detached"):
        lines.append(
            f"  detached          : {names(summary['detached'])} "
            "(waiting for a draft of their own with the Belege that carry them)"
        )
    if summary.get("mark_lapsed"):
        lines.append(
            f"  mark lapsed       : {names(summary['mark_lapsed'])} "
            "(an agent wrote a later Fassung; Owner marks again at the Werkbank)"
        )
    if summary.get("wordings"):
        lines.append(
            "  later Fassungen   : "
            + ", ".join(f"{label} (Fassung {n})" for label, n in sorted(summary["wordings"].items()))
        )
    if summary.get("list_state") is not None:
        lines.append(
            "  list state        : "
            + json.dumps(summary["list_state"], sort_keys=True)
            + " (give it to --write as --expected-state)"
        )
    return lines


def finish_list(
    root: Path,
    list_path: Path,
    say_so: dict,
    to_write: list,
    moment: datetime,
    trace: str | None,
    dolt_result: dict | None,
) -> dict:
    """After the write: the line below the list, the answers file, the list.

    The answers file moves to the harvested folder under the act's time, so a
    later say-so on the same list is a new file and this one is never applied
    twice (L4).  The list follows only when every draft has entered (L6 "A
    list entered in parts"); until then it waits, carrying one line per act.
    """
    ids_by_line = {entry.line: entry.statement_id for entry in to_write}
    pairs = [(label, ids_by_line[line]) for label, line in say_so["pairs"] if line in ids_by_line]
    # The act is in the store by now, so nothing here may refuse: a taken name
    # gets a counter, and the line below the list, which keeps a draft from
    # entering twice, is written before anything moves.
    answers_file = Path(say_so["answers_file"])
    base_name = answers_file.name.replace(
        lists.ANSWERS_SUFFIX, f".answers.{moment.strftime('%Y%m%dT%H%M%S%fZ')}"
    )
    target = Path(root) / HARVESTED / f"{base_name}.jsonl"
    counter = 1
    while target.exists():
        counter += 1
        target = Path(root) / HARVESTED / f"{base_name}-{counter}.jsonl"
    commit_hash = ((dolt_result or {}).get("commit") or {}).get("commit_hash")
    line = lists.entered_line(stamp(moment), pairs, target.name, commit_hash)
    text = list_path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        text += "\n"
    write_atomic(list_path, text + line + "\n")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(answers_file), str(target))

    entered = set(say_so["entered"]) | {label for label, _ in pairs}
    waiting = [label for label in say_so["drafts"] if label not in entered]
    list_moved = None
    wordings_moved = None
    if not waiting:
        moved = move_to_harvested(
            root,
            list_path,
            harvested_line(moment, [sid for _, sid in pairs], trace, (dolt_result or {}).get("commit")),
        )
        list_moved = moved.get("relative") if moved.get("moved") else None
        # The Fassungen go with their list and nowhere else: not at a partial
        # entry, as the answers file does, and not when the list stays.
        from .waiting_wordings import wordings_path

        wordings = wordings_path(list_path)
        if list_moved and wordings.is_file() and not wordings.is_symlink():
            carried = move_to_harvested(root, wordings, "")
            wordings_moved = carried.get("relative") if carried.get("moved") else None
    return {
        "line": line,
        "answers_to": str(target.relative_to(root)),
        "list_moved": list_moved,
        "wordings_moved": wordings_moved,
        "waiting": len(waiting),
    }


# --- writing the database (L6 phase two) ------------------------------------

# The sitting Owner's own entries are recorded under.  One per day, not one per
# ingestion: his attestation at entry is a ruling he made that day, and a
# scheme with a run counter in it would invent a sitting he never sat.  The
# name is stable, so a second ingestion of his on the same day appends its
# rulings to the same sitting rather than opening a new one.
DOOR_SITTING_KIND = "door"


def door_sitting(moment: datetime) -> str:
    """door_<date> — the sitting Owner's own entries of that day are recorded under."""
    return f"door_{moment.date().isoformat()}"


def next_ruling_position(root: Path, sitting: str) -> int:
    """One past the last position this sitting already holds.

    The rulings table is append-only and its rows carry Owner's order; a second
    ingestion on the same day continues that order instead of restarting it.
    """
    rows = store_module.dolt_rows(
        root,
        "SELECT COALESCE(MAX(`position`), 0) AS `top` FROM `rulings` WHERE `sitting` = "
        + store_module.sql_literal(sitting),
        ("top",),
    )
    return int(rows[0]["top"] or 0) + 1 if rows else 1


def dolt_plan(root: Path, to_write: list, by: str, moment: datetime) -> dict:
    """Every row this ingestion would write, and the commit's counts."""
    when = stamp(moment)
    statements, belege, links, rulings = [], [], [], []
    statement_links: list = []
    for entry in to_write:
        record = entry.record
        statements.append(store_module.statement_row_from_record(record, by, when))
        for position, beleg in enumerate(record.get("belege") or []):
            belege.append(store_module.beleg_row_from_record(record["id"], position, beleg))
        for term in record.get("terms") or []:
            links.append({"statement_id": record["id"], "term_id": term})
        statement_links += store_module.statement_link_rows_from_record(record)

    attested = [e for e in to_write if e.status == STATUS_BY_HAND["owner"]]
    sitting = door_sitting(moment)
    if attested:
        position = next_ruling_position(root, sitting)
        for offset, entry in enumerate(attested):
            # L6 Open 1, settled with the approval: a ruling row for every
            # statement Owner enters himself, so the replay stays complete.  It is
            # applied the moment it is written — the attestation IS the entry.
            rulings.append(
                {
                    "sitting": sitting,
                    "position": position + offset,
                    "statement_id": entry.statement_id,
                    "response": "ja",
                    "note": entry.ruling_note,
                    "corrected_text": None,
                    "relevance_override": None,
                    "ts": when,
                    "applied_at": when,
                }
            )
    return {
        "statements": statements,
        "belege": belege,
        "statement_terms": links,
        "statement_links": statement_links,
        "rulings": rulings,
        "sitting": sitting if attested else None,
        "sitting_row": {
            "name": sitting,
            "rulings_file": None,
            "task_file": None,
            "kind": DOOR_SITTING_KIND,
            "served": None,
            "imported_at": None,
            "applied_at": when,
        },
    }


def dolt_script_for(plan: dict) -> str:
    """The whole SQL of one Ingest, in the order the foreign keys need.

    The statements with their Belege and term links, and — for Owner's own
    entries — the day's sitting and the ruling row each attestation is (L6
    Open 1: the statuses stay recomputable from the rulings).  It goes into
    one transaction and one commit, so this builds a script and runs none.
    """
    parts = store_module.statement_rows_sql(
        plan["statements"],
        plan["belege"],
        plan["statement_terms"],
        plan["statement_links"],
    )
    if plan["rulings"]:
        parts.append(
            store_module.upsert_sql(
                "sittings",
                SITTING_COLUMNS,
                [plan["sitting_row"]],
                ("kind", "applied_at"),
            )
        )
        parts += store_module.insert_statements("rulings", RULING_COLUMNS, plan["rulings"])
    return "\n".join(parts)


def dolt_commit_message(
    plan: dict, by: str, source_name: str, trace: str | None, status: str | None = None
) -> str:
    """What this act is called in the history: how many, by whom, from where.

    L6: "every act of the door is one commit with the act as its message".
    The Belegwerk trace is in it, so a wording can be traced back to the
    verification run its Beleg came through.  A status Owner asked for with
    --status stands beside his hand, so the history says why his entry is
    not attested.
    """
    hand = f"by {by}, status {status}," if status else f"by {by}"
    return (
        f"ingest: {len(plan['statements'])} statements {hand} from {source_name} "
        f"· trace {trace or 'none'}"
    )


def write_dolt(
    root: Path,
    to_write: list,
    by: str,
    moment: datetime,
    trace: str | None,
    source_name: str,
    status: str | None = None,
) -> dict:
    """The whole ingestion as one transaction and one commit (L6).

    All or nothing is the transaction's: a script that fails halfway takes
    everything it wrote with it, and the store is as it was.

    Before it, the schema: a database made before the table Beleg has no
    columns for one, and every Beleg this act writes names them.  The
    migration is idempotent, asks the catalogue first and writes nothing where
    the columns are there, and it is its own commit (L6: every schema change
    is a commit) because DDL cannot ride inside the act's transaction.  Owner
    asked for it when an ingestion meets a table Beleg; it runs for every
    ingestion that writes a Beleg at all, because the INSERT names the columns
    either way and a passage-only act must not be the one that finds out.
    """
    added = store_module.ensure_beleg_columns(root)
    statement_added = store_module.ensure_statement_columns(root)
    # Owner's own entry writes a rulings row, and that INSERT names every column
    # the table has today, `grund` among them .  Same reason as
    # the Beleg columns: the INSERT names them either way, so the migration
    # runs before the act rather than letting the act find out.
    ruling_added = store_module.ensure_ruling_columns(root)
    # And the links table, for the same reason: a derived statement's premises
    # are rows in it, and a database made before it existed has no such table
    # .  Idempotent, its own commit, no data touched.
    link_added = store_module.ensure_statement_link_table(root)
    plan = dolt_plan(root, to_write, by, moment)
    plan["schema_added"] = added
    plan["statement_schema_added"] = statement_added
    plan["ruling_schema_added"] = ruling_added
    plan["link_schema_added"] = link_added
    plan["commit"] = store_module.dolt_act(
        root, dolt_script_for(plan), dolt_commit_message(plan, by, source_name, trace, status)
    )
    return plan


def run_integrity_check(root: Path) -> tuple[int, str, str]:
    """system/check_integrity.py <store root> — its last line, and the whole output."""
    script = Path(__file__).resolve().parents[1] / "check_integrity.py"
    done = subprocess.run(
        [sys.executable, str(script), str(root)],
        capture_output=True,
        text=True,
    )
    output = (done.stdout or "") + (done.stderr or "")
    lines = [line for line in output.splitlines() if line.strip()]
    return done.returncode, (lines[-1] if lines else ""), output


# --- rendering --------------------------------------------------------------


def indent(text: str, prefix: str) -> list[str]:
    """Every line of the text behind the same prefix; one empty line for nothing."""
    return [prefix + line for line in (text or "").splitlines()] or [prefix]


def selector_of(report: dict) -> str:
    """Where in the document this Beleg points, in one line, by its shape."""
    if report["shape"] == "table":
        return (
            f"doc {report['doc_id']} table {report['table']} · row {report['row']!r} · "
            f"column {report['column']!r} = {report['value']!r}"
        )
    return f"doc {report['doc_id']} {report['text_start']}–{report['text_end']}"


def render_beleg(report: dict, position: int) -> list[str]:
    """One Beleg's verification as the report shows it.

    Verified: the printed pages, the route the text came by, the badges the
    material earns, the work, the locator.  Not verified: the reason, which is
    what refuses the whole ingestion.
    """
    where = selector_of(report)
    if not report["verified"]:
        return [
            f"  Beleg {position} · NOT VERIFIED · {where}",
            f"      {report['reason']}",
        ]
    pages = ", ".join(report["printed_pages"]) or "none recorded"
    badges = (" · badges " + ", ".join(report["badges"])) if report["badges"] else ""
    lines = [
        f"  Beleg {position} · verified · printed pages {pages} · "
        f"route {report['route']}{badges}",
        f"      {where}",
    ]
    if report.get("work"):
        how = "derived" if report.get("work_derived") else "as given"
        lines.append(f"      work ({how}): {report['work']}")
    if report.get("citation"):
        lines.append(f"      {report['citation']}")
    return lines


def render_entry(entry: Entry) -> list[str]:
    """One line of the ingestion file, and what became of it.

    The id and status it would enter under, or every refusal it earned; its
    Belege; a re-found wording as a proposed merge (hard rule 5: duplicates
    are merged, never discarded); a same-span re-read named rather than
    silently dropped.
    """
    refused = bool(entry.refusals or entry.beleg_failures)
    if entry.refusals:
        head = f"line {entry.line} · REFUSED"
    elif entry.beleg_failures:
        head = f"line {entry.line} · REFUSED (a Beleg did not verify)"
    elif entry.same_span_of is not None:
        head = f"line {entry.line} · not written · the same spans already carry {entry.same_span_of}"
    else:
        head = f"line {entry.line} · {entry.statement_id} · {entry.status}"
    lines = [head]
    lines += indent(entry.text.strip(), "  ")
    # What a derived statement rests on, in the order it names it, and how Owner
    # says the conclusion follows.  Shown on the dry run as well, because what
    # --write does is what the dry run showed.
    if entry.derived_from:
        lines.append("  abgeleitet aus: " + ", ".join(entry.derived_from))
        if entry.derivation:
            lines += indent("Ableitung: " + entry.derivation, "  ")
        if entry.given.get("belege"):
            lines.append(
                "  (this derived statement also carries a Beleg of its own — allowed, "
                "and said here so it is not read as an oversight)"
            )
        elif not refused:
            lines.append(
                "  → no Beleg of its own: its evidence is the statements above "
                "(no_support_found stays false)"
            )
    if entry.supports:
        lines.append("  gestützt durch: " + ", ".join(entry.supports))
    if entry.ruling_note:
        lines.append(f"  Notiz: {entry.ruling_note}")
    for refusal in entry.refusals:
        lines.append(f"  refused: {refusal}")
    for position, report in enumerate(entry.beleg_reports, 1):
        lines += render_beleg(report, position)
    if entry.duplicate_note:
        lines.append(f"  merge candidate: {entry.duplicate_note}")
        if not refused and entry.merge_candidate and entry.merge_candidate.get("target_id"):
            lines.append(
                f"  → enters proposed, carrying merge_candidate "
                f"{entry.merge_candidate['target_id']} (merging is Owner's ruling)"
            )
    if entry.same_span_of is not None:
        if refused:
            lines.append(
                f"  (the same wording on the same spans already carries "
                f"{entry.same_span_of} — this line may simply be dropped)"
            )
        else:
            lines.append(
                "  → a same-span re-read: same wording, same spans. Not written, "
                "and not dropped either — it is on this list."
            )
    return lines


def render_report(
    entries: list[Entry],
    file_refusals: list,
    input_path: Path,
    target: str,
    root: Path,
    by: str,
    trace: str | None,
    written: bool,
    status: str | None = None,
) -> list[str]:
    """The whole ingestion as Owner reads it: what it would write, and what it refuses.

    The same text for the dry run and for the act, distinguished by its first
    line, so what --write does is what the dry run showed.
    """
    head = (
        "ingest · WRITTEN" if written else "ingest · dry run, nothing is written (--write performs it)"
    )
    lines = [head]
    form = (
        " · the note's one jsonl block (the prose is not read)"
        if Path(input_path).suffix.casefold() == NOTE_SUFFIX
        else ""
    )
    lines.append(
        f"  input: {input_path} · {len(entries) + len(file_refusals)} lines{form}"
    )
    if by == OWNER() and status == PROPOSED:
        lines.append(
            "  by: Owner, status proposed (--status) — every record enters proposed, "
            "entered by Owner, with no ruling: it waits for his ruling"
        )
    elif by == OWNER():
        lines.append(
            "  by: Owner — a statement with a Beleg enters attested, one without it "
            "conjectured (L4 rule 6, Open 1); a derived one enters attested, "
            "Beleg or no Beleg "
        )
    else:
        lines.append("  by: agent — every record enters proposed (L4: an agent writes no other status)")
    lines.append(f"  trace: {trace or 'none — no Beleg to verify in this ingestion'}")
    lines.append(f"  {'wrote' if written else 'would write'}: {target}")
    lines.append("")
    for refusal in file_refusals:
        lines.append(f"REFUSED · {refusal}")
    if file_refusals:
        lines.append("")
    for entry in entries:
        lines += render_entry(entry)
        lines.append("")

    refused = [e for e in entries if e.refusals or e.beleg_failures]
    same_span = [e for e in entries if not e.refusals and not e.beleg_failures and e.same_span_of]
    merges = [e for e in entries if e.merge_candidate is not None and e.record is not None]
    belege = [r for e in entries for r in e.beleg_reports]
    ok = [r for r in belege if r["verified"]]
    lines.append("--- summary")
    lines.append(
        f"  {len(entries) + len(file_refusals)} records · "
        f"{len([e for e in entries if e.written])} to write · "
        f"{len(same_span)} same-span re-reads · "
        f"{len(refused) + len(file_refusals)} refused"
    )
    lines.append(f"  {len(belege)} Belege · {len(ok)} verified · {len(belege) - len(ok)} not")
    if merges:
        lines.append(f"  {len(merges)} proposed merges (a re-found wording, its own Beleg with it)")
    derived = [e for e in entries if e.derived_from and e.record is not None]
    if derived:
        lines.append(
            f"  {len(derived)} derived statements · "
            + " · ".join(
                f"{e.statement_id} from {', '.join(e.derived_from)} → {e.status}"
                for e in derived
            )
        )
    return lines


def as_json(
    entries: list[Entry],
    file_refusals: list,
    input_path: Path,
    target: str,
    root: Path,
    by: str,
    trace: str | None,
    written: bool,
    rulings: str | None,
    integrity: str | None,
    commit: dict | None = None,
    status: str | None = None,
) -> dict:
    """The same report as one JSON object, for a caller that is not a person."""
    return {
        "act": "ingest",
        "by": by,
        "status_asked": status,
        "written": written,
        "trace_id": trace,
        "input": str(input_path),
        "target": target,
        "rulings_file": rulings,
        "integrity": integrity,
        "commit": commit,
        "refusals": list(file_refusals),
        "records": [
            {
                "line": entry.line,
                "id": entry.statement_id,
                "status": entry.status,
                "action": (
                    "refused"
                    if entry.refusals or entry.beleg_failures
                    else "same-span re-read"
                    if entry.same_span_of
                    else "write"
                ),
                "same_span_of": entry.same_span_of,
                "derived_from": entry.derived_from,
                "derivation": entry.derivation or None,
                "merge_candidate": entry.merge_candidate,
                "refusals": list(entry.refusals),
                "belege": [
                    {
                        key: report.get(key)
                        for key in (
                            "shape",
                            "doc_id",
                            "text_start",
                            "text_end",
                            "table",
                            "row",
                            "column",
                            "value",
                            "verified",
                            "reason",
                            "printed_pages",
                            "route",
                            "work",
                            "work_derived",
                            "badges",
                        )
                    }
                    for report in entry.beleg_reports
                ],
                "record": entry.record,
            }
            for entry in entries
        ],
    }


# --- the act, without its report --------------------------------------------


def check_status(by: str, status: str | None, answers=None) -> None:
    """--status is Owner's to ask for, on his own entry, and only `proposed`.

    Under --by agent there is nothing to ask for: an agent's entry is proposed
    already and may be nothing else (L4).  Under --answers the drafts Owner marked
    on a list enter as his, attested (L4, Ingest from a list); a list's say-so
    is not the place to hold them back.  Both are refusals, never a silent
    ignore, so the option cannot seem to have done something it did not.
    """
    if status is None:
        return
    if status not in STATUS_CHOICES:
        raise StoreError(
            f"--status {status!r}: the only status Owner may ask for is "
            + ", ".join(STATUS_CHOICES)
        )
    if by != OWNER():
        raise StoreError(
            f"--status {status} is Owner's to ask for: an agent's entry enters proposed "
            "and nothing else (L4), so there is no status to choose. Run it with "
            f"--by {OWNER()}, or leave --status out."
        )
    if answers is not None:
        raise StoreError(
            "--status does not apply to --answers: the drafts Owner marked on a list "
            "enter as his, attested (L4, Ingest from a list)"
        )


@dataclass
class Act:
    """One ingestion as the door decided it, and, with write, wrote it."""

    backend: str
    moment: datetime
    entries: list
    file_refusals: list
    target_label: str
    trace: str | None
    failed: bool
    to_write: list
    attested: list
    written: bool = False
    rulings_where: str | None = None
    dolt_result: dict | None = None
    # The plan a write found when it differed from the dry run it was given.
    changed: list | None = None


def planned_records(to_write: list) -> list:
    """What a write would enter: status, wording, spans, merge target.

    The id is left out, and so is everything else that moves between two
    runs of the same ingestion (verification time, trace, origin stamp): two
    plans are the same act when these agree.
    """
    return [
        {
            "line": entry.line,
            "status": entry.status,
            "text": entry.record["text"],
            "belege": [list(spans_of(beleg)) for beleg in entry.record.get("belege") or []],
            "merge_candidate": (entry.merge_candidate or {}).get("target_id"),
        }
        for entry in to_write
    ]


def decide(
    root: Path,
    rows: list,
    file_refusals: list,
    *,
    by: str,
    write: bool,
    door,
    source_name: str,
    label: str,
    moment: datetime,
    status: str | None = None,
    notes: dict | None = None,
    expected: list | None = None,
) -> Act:
    """Plan one ingestion and, with `write`, perform it: the act without its report.

    Every record checked, every Beleg re-verified, and one refused record or
    one Beleg that does not verify stops the whole act.  The write is one act:
    over the database one transaction, one commit and the backup after it
    (store.dolt_act); over the files one new file and Owner's ruling lines.

    `expected` is the plan of the dry run the caller showed (planned_records):
    a write whose own plan differs writes nothing and returns that plan in
    `changed`, because what --write does must be what the dry run showed.
    """
    root = Path(root)
    backend = store_module.choose_backend(root)
    store = store_module.load_store(root)
    store.require_unique_ids()
    kinds = load_kinds(root)

    # Over the database an ingestion writes rows, not a file, and the id is
    # what keeps two acts apart; over the files one ingestion writes one new
    # file, and appending to a finished one would blur two acts into one.
    target = target_path(root, moment, label)
    if backend == "dolt":
        target_label = "the store's statements table (db)"
    else:
        target_label = str(target.relative_to(root))
        if target.exists():
            raise StoreError(
                f"{target_label} already exists — one ingestion writes one new "
                "file, and appending to a finished one would blur two acts into one. "
                "Give --label a different name."
            )

    # The Belegwerk is opened when there is something to verify, and only then:
    # a conjecture of Owner's carries no Beleg, and nothing about entering it needs
    # the Belegwerk to be running.  Its origin line then names no trace.
    trace = None
    if any(record.get("belege") for _, record in rows):
        door, trace = open_belegwerk(door)

    entries = plan(store, rows, by, door, trace, moment, source_name, kinds, status)
    if notes is not None:
        for entry in entries:
            entry.ruling_note = notes.get(entry.line)

    failed = bool(file_refusals) or any(e.refusals or e.beleg_failures for e in entries)
    to_write = [e for e in entries if e.written]
    act = Act(
        backend=backend,
        moment=moment,
        entries=entries,
        file_refusals=list(file_refusals),
        target_label=target_label,
        trace=trace,
        failed=failed,
        to_write=to_write,
        attested=[e for e in to_write if e.status == STATUS_BY_HAND["owner"]],
    )
    if not write or failed or not to_write:
        return act
    if expected is not None and planned_records(to_write) != expected:
        act.changed = planned_records(to_write)
        return act

    if backend == "dolt":
        act.dolt_result = write_dolt(root, to_write, by, moment, trace, source_name, status)
        if act.dolt_result["rulings"]:
            act.rulings_where = f"the rulings table, sitting {act.dolt_result['sitting']}"
    else:
        store_module.require_file_write_backend(root, "ingest")
        rows_out = sorted((e.record for e in to_write), key=lambda r: id_sort_key(r["id"]))
        write_atomic(target, dump_jsonl(rows_out))
        if act.attested:
            path = rulings_path(root, moment)
            append_rulings(
                path,
                [ruling_line(e.statement_id, moment, e.ruling_note) for e in act.attested],
            )
            act.rulings_where = str(path.relative_to(root))
    act.written = True
    return act


def enter_records(
    root: Path,
    records: list,
    *,
    by: str,
    source_name: str,
    write: bool = False,
    status: str | None = None,
    door=None,
    expected: list | None = None,
) -> dict:
    """The Ingest act in-process, for a program of this repository (the Werkbank).

    The same act as `ingest FILE --by BY [--status proposed] [--write]` over a
    file holding these records, one per line: the same checks, every Beleg
    re-verified, one act, one commit, the backup after it.  Nothing is printed
    on standard output (the backup's lines go to standard error, as after
    every act).  The answer is the report `--json` prints, plus `failed`,
    `planned` (planned_records: pass a dry run's `planned` as `expected` to
    the write) and `changed` (the write's own plan where it differed from
    `expected`; then nothing was written).
    """
    root = Path(root)
    check_status(by, status)
    moment = now()
    rows, file_refusals = [], []
    for number, record in enumerate(records or [], 1):
        if isinstance(record, dict):
            rows.append((number, record))
        else:
            file_refusals.append(f"line {number}: not an object — one record per line")
    if not rows and not file_refusals:
        raise StoreError("no records — an ingestion of nothing is not an act")
    label = sanitise_label(f"{source_name}{moment.strftime('-%H%M%S%f')}")
    if not label:
        raise StoreError(f"the source name {source_name!r} leaves nothing usable as a label")
    act = decide(
        root, rows, file_refusals, by=by, write=write, door=door,
        source_name=source_name, label=label, moment=moment, status=status,
        expected=expected,
    )
    payload = as_json(
        act.entries, act.file_refusals, Path(source_name), act.target_label, root, by,
        act.trace, act.written, act.rulings_where, None,
        act.dolt_result["commit"] if act.dolt_result else None, status,
    )
    payload["failed"] = act.failed
    payload["planned"] = planned_records(act.to_write)
    payload["changed"] = act.changed
    if act.written and act.backend != "dolt":
        code, last, _ = run_integrity_check(root)
        payload["integrity"] = last
        payload["integrity_ok"] = code == 0 and last == "integrity: OK"
    return payload


def enter_list(
    root: Path,
    list_path: Path,
    *,
    expected_state: dict | None,
    expected_selection: dict | None = None,
    doors=None,
    write: bool = True,
) -> dict:
    """Ingest from a list in-process: Owner's click on Eintragen at the Kontrollblick.

    The same act as `ingest LIST --answers --by OWNER_TOKEN`, for the Werkbank (L4, L6
    "Owner at the Werkbank, entry from a list").  Everything happens under the
    waiting room's lock: the list's state is compared with `expected_state`
    and the drafts to enter, with their Fassung numbers, with
    `expected_selection`, both as the page showed them; any difference
    refuses with state `changed` and nothing is written.  Then the dry run,
    and with `write` the write given the dry run's plan (planned_records): one
    act, one commit, the backup after it; the entered line below the list,
    the answers file to the harvested folder, and the list with its
    Fassungen file too when every draft has entered.

    `doors` makes a door to the Belegwerk for each run (the live loopback
    client when it is None).  The answer is one dict: `state` is changed,
    refused, nothing, ready, changed_plan or entered.
    """
    from .waiting_storage import lock_waiting_room

    root, list_path = Path(root), Path(list_path)
    make = doors or (lambda: None)
    out = {"ok": False, "list": list_path.name, "state": "refused", "problems": []}
    with lock_waiting_room(root):
        say_so = say_so_for(root, list_path)
        state, selection = say_so["list_state"], say_so["selection"]
        out.update(list_state=state, selection=selection, say_so=say_so["summary"])
        changes = {
            "state": state_changes(expected_state, state) if expected_state is not None else [],
            "selection": selection_changes(expected_selection, selection)
            if expected_selection is not None
            else {"added": [], "removed": [], "reworded": []},
        }
        if changes["state"] or any(changes["selection"].values()):
            out.update(state="changed", changes=changes)
            out["problems"].append("the list changed after the page was shown; nothing written")
            return out
        if not say_so["rows"]:
            out.update(state="nothing")
            out["problems"].append("no draft is marked to enter")
            return out
        moment = now()
        label = sanitise_label(f"{list_path.stem}{moment.strftime('-%H%M%S%f')}")
        common = dict(
            by=OWNER(), source_name=list_path.name, label=label, moment=moment,
            notes=say_so["notes"],
        )
        dry = decide(root, say_so["rows"], say_so["refusals"], write=False, door=make(), **common)
        out["report"] = as_json(
            dry.entries, dry.file_refusals, list_path, dry.target_label, root, OWNER(),
            dry.trace, False, None, None,
        )
        out["planned"] = planned_records(dry.to_write)
        if dry.failed:
            out["problems"] += list(dry.file_refusals) + [
                refusal for entry in dry.entries for refusal in entry.refusals
            ] + [
                f"line {entry.line}: a Beleg does not verify"
                for entry in dry.entries if entry.beleg_failures
            ]
            return out
        if not dry.to_write:
            out.update(state="nothing")
            out["problems"].append("every marked draft is in the store already, on the same spans")
            return out
        if not write:
            out.update(ok=True, state="ready")
            return out
        act = decide(
            root, say_so["rows"], say_so["refusals"], write=True, door=make(),
            expected=out["planned"], **common,
        )
        if act.changed is not None:
            out.update(state="changed_plan", changed=act.changed)
            out["problems"].append("what the write would enter differs from its dry run; nothing written")
            return out
        if not act.written:
            out["problems"].append("the door wrote nothing")
            return out
        finished = finish_list(root, list_path, say_so, act.to_write, moment, act.trace, act.dolt_result)
        by_line = {entry.line: entry.statement_id for entry in act.to_write}
        out.update(
            ok=True,
            state="entered",
            entered=[
                {"label": draft, "id": by_line[line], "wording": selection.get(draft)}
                for draft, line in say_so["pairs"] if line in by_line
            ],
            commit=(act.dolt_result or {}).get("commit"),
            finished=finished,
            report=as_json(
                act.entries, act.file_refusals, list_path, act.target_label, root, OWNER(),
                act.trace, True, act.rulings_where, None,
                act.dolt_result["commit"] if act.dolt_result else None,
            ),
        )
        return out


# --- the command ------------------------------------------------------------


def run(args, door=None) -> int:
    """Serialize waiting-room publication, answers and ingestion writes."""
    if args.write and waiting_place(Path(args.store), Path(args.file)) is not None:
        from .waiting_storage import lock_waiting_room

        with lock_waiting_room(Path(args.store)):
            return run_ingestion(args, door=door)
    return run_ingestion(args, door=door)


def parse_expected_state(value) -> dict:
    """--expected-state: the list state the dry run printed, as one JSON object."""
    try:
        state = json.loads(value)
    except (TypeError, ValueError) as error:
        raise StoreError(f"--expected-state is no JSON object: {error}") from error
    keys = {"revision", "answers", "entered", "wordings"}
    if (
        not isinstance(state, dict)
        or set(state) != keys
        or not all(whole_number(v) and v >= 0 for v in state.values())
    ):
        raise StoreError(
            "--expected-state needs the dry run's list state: revision, answers, "
            "entered and wordings, each a whole number"
        )
    return state


def state_changes(expected: dict, state: dict) -> list[dict]:
    """What differs between the list state a caller saw and the one now."""
    return [
        {"key": key, "was": expected.get(key), "now": state.get(key)}
        for key in ("revision", "answers", "entered", "wordings")
        if expected.get(key) != state.get(key)
    ]


def selection_changes(expected: dict, selection: dict) -> dict:
    """What differs between the drafts a page showed, with their Fassungen, and now."""
    return {
        "added": sorted(set(selection) - set(expected)),
        "removed": sorted(set(expected) - set(selection)),
        "reworded": sorted(
            label for label in set(expected) & set(selection)
            if expected[label] != selection[label]
        ),
    }


def run_ingestion(args, door=None) -> int:
    """Take an ingestion file in and write its records (Ingest, L4).

    Every line is checked, every Beleg re-verified in the Belegwerk, and one
    refused record or one span that does not verify stops the whole file.
    Dry run by default: without --write nothing is touched.
    """
    root = Path(args.store)
    input_path = Path(args.file)
    moment = now()
    status = getattr(args, "status", None)
    check_status(args.by, status, getattr(args, "answers", None))
    from .waiting_wordings import is_wordings_file

    if is_wordings_file(input_path):
        raise StoreError(
            f"{input_path.name} holds the later Fassungen of a list's drafts; they "
            f"enter only with their list (ingest LIST --answers --by {OWNER()})"
        )

    say_so = None
    if getattr(args, "answers", None) is not None:
        expected_state = getattr(args, "expected_state", None)
        if args.write:
            # run() holds the waiting room's lock for the whole act: the state
            # compared here is the state the write reads.
            say_so = read_say_so(root, input_path, args)
            if say_so["list_state"] is not None:
                if expected_state is None:
                    raise StoreError(
                        "--write on a list needs --expected-state: run the dry run, "
                        "compare it with what Owner approved, and give its list state"
                    )
                differences = state_changes(parse_expected_state(expected_state), say_so["list_state"])
                if differences:
                    raise StoreError(
                        "the list changed after its dry run ("
                        + ", ".join(f"{d['key']} {d['was']} → {d['now']}" for d in differences)
                        + "); nothing was written. Run the dry run again and discuss "
                        "what changed with Owner"
                    )
        else:
            from .waiting_storage import read_waiting_room

            with read_waiting_room(root):
                say_so = read_say_so(root, input_path, args)
        rows, file_refusals = say_so["rows"], say_so["refusals"]
    else:
        rows, file_refusals = read_ingestion_file(input_path)

    # A list is entered in parts, possibly twice a day; each part is its own
    # act and, over the files, its own file.
    default_label = input_path.stem + (moment.strftime("-%H%M%S%f") if say_so is not None else "")
    label = sanitise_label(args.label or default_label)
    if not label:
        raise StoreError(
            f"the label {(args.label or input_path.stem)!r} leaves nothing usable in a "
            "file name; give --label"
        )

    act = decide(
        root, rows, file_refusals, by=args.by, write=args.write, door=door,
        source_name=input_path.name, label=label, moment=moment, status=status,
        notes=say_so["notes"] if say_so is not None else None,
    )
    entries, file_refusals, trace = act.entries, act.file_refusals, act.trace
    backend, target_label = act.backend, act.target_label
    failed, to_write, attested = act.failed, act.to_write, act.attested
    written, rulings_where, dolt_result = act.written, act.rulings_where, act.dolt_result
    integrity_line = None

    # The waiting room empties only for an act that really happened: a file
    # moves after the records are in the store, never before, and never for a
    # dry run or a refusal .
    moved = None
    finished = None
    if written and say_so is not None:
        finished = finish_list(root, input_path, say_so, to_write, moment, trace, dolt_result)
    elif written and waiting_place(root, input_path) is not None:
        moved = move_to_harvested(
            root,
            input_path,
            harvested_line(
                moment,
                [e.statement_id for e in to_write],
                trace,
                dolt_result["commit"] if dolt_result else None,
            ),
        )

    if args.json:
        payload = as_json(
            entries, file_refusals, input_path, target_label, root, args.by, trace,
            written, rulings_where, integrity_line,
            dolt_result["commit"] if dolt_result else None, status,
        )
        payload["moved"] = moved
        if say_so is not None:
            payload["say_so"] = say_so["summary"]
            payload["list_state"] = say_so["list_state"]
            payload["list"] = finished
        payload["schema_added"] = (dolt_result or {}).get("schema_added") or []
        if written and backend != "dolt":
            code, last, _ = run_integrity_check(root)
            payload["integrity"] = last
            print(json.dumps(payload, ensure_ascii=False, indent=1))
            return 0 if (code == 0 and last == "integrity: OK") else 1
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 1 if failed else 0

    if say_so is not None:
        for line in render_say_so(say_so["summary"]):
            print(line)
        print()
    for line in render_report(
        entries, file_refusals, input_path, target_label, root, args.by, trace, written,
        status,
    ):
        print(line)

    if failed:
        print()
        print(
            "nothing was written. One ingestion is one act: a refused record or a "
            "Beleg that does not verify stops the whole file."
        )
        return 1
    if not to_write:
        print()
        print("nothing to write — every record was already in the store, on the same spans.")
        return 0
    if not args.write:
        print()
        print(f"dry run. Run again with --write to enter these {len(to_write)} statements.")
        return 0

    print()
    print(f"wrote {len(to_write)} statements to {target_label}")
    if rulings_where is not None:
        print(
            f"wrote {len(attested)} ruling{'' if len(attested) == 1 else 's'} to "
            f"{rulings_where} — every attestation of Owner's has its ruling record (L6)"
        )
    if finished is not None:
        print(f"below the list: {finished['line']}")
        print(f"answers file moved to {finished['answers_to']}")
        if finished["list_moved"]:
            print(f"every draft has entered; the list moved to {finished['list_moved']}")
            if finished.get("wordings_moved"):
                print(f"its Fassungen moved with it: {finished['wordings_moved']}")
        else:
            print(f"the list stays in the waiting room: {finished['waiting']} drafts wait")
    if moved is not None:
        if moved["moved"]:
            print(f"moved out of the waiting room: {moved['relative']}")
            if moved["line"]:
                print(f"  {moved['line']}")
            else:
                print(
                    "  (moved untouched — the line at the end belongs to the note "
                    "form; prose would make a JSON Lines file unreadable)"
                )
        else:
            print(f"NOT moved out of the waiting room: {moved['reason']}")
    if dolt_result is not None:
        if dolt_result.get("schema_added"):
            print(
                "schema: belege."
                + ", belege.".join(dolt_result["schema_added"])
                + f" added — {store_module.BELEG_COLUMNS_COMMIT}, its own commit"
            )
        for entry in dolt_result.get("statement_schema_added") or []:
            # A column and the vocabulary's third value are two migrations with
            # two commits; the line names the one that ran.
            commit_message = (
                store_module.STATEMENT_AUTHOR_VOCAB_COMMIT
                if entry.startswith("statement_author vocab")
                else store_module.STATEMENT_COLUMNS_COMMIT
            )
            print(f"schema: statements.{entry} added — {commit_message}, its own commit")
        for table in dolt_result.get("link_schema_added") or []:
            print(
                f"schema: {table} table added — "
                f"{store_module.STATEMENT_LINK_TABLE_COMMIT}, its own commit"
            )
        commit = dolt_result["commit"]
        print(
            f"one commit: {(commit.get('commit_hash') or '?')[:12]} "
            f"{commit.get('message') or ''}"
        )
        # The phase-1 checker reads the JSON Lines files, and over a store that
        # has moved they are a copy nobody looks at: running it here would
        # report on the wrong thing.  What holds this act together is the
        # transaction and the schema's own constraints (L6, Technology).
        print(
            "integrity: the schema refused nothing and the act is one commit "
            "(the phase-1 checker reads the files, not the database)"
        )
        return 0
    code, last, output = run_integrity_check(root)
    print(last or "(the integrity check printed nothing)")
    if code != 0 or last != "integrity: OK":
        print()
        print("the store was written and the integrity check did not pass. Its output:")
        for line in output.splitlines():
            print(f"  {line}")
        return 1
    return 0


# --- wiring -----------------------------------------------------------------

INGEST_HELP = "bring statements into the store, with their Belege re-verified"
INGEST_DESCRIPTION = """\
Bring statements into the store through the door, from a file in the ingestion
format: one JSON record per line, the sentence and one or more Belege, each
resolving in the Belegwerk on its own.

Two files carry it.  A .jsonl file is the records themselves.  A harvest note
(.md) is one file for both readers: the thread's prose for Owner and exactly one
fenced block tagged jsonl for the door, which reads the block and never the
prose.  Zero blocks or two are a refusal.  A file ingested out of the waiting
room (<store>/waiting/) moves to <store>/harvested/ afterwards, the note with
one line at its end naming the act — nothing moves on a dry run or a refusal.

A Beleg is a passage (doc_id, text_start, text_end, quote) or a table cell
(doc_id, table, row, column, value), never a mixture of the two.  A passage is
re-verified through cite(), a table cell through table(); an old locator is
never trusted.  printed_pages and work are optional in both: the pages come
from the Belegwerk, and the work is derived from papers(doc_ids=[doc_id])
where the ingestion gives none and kept as written where it does.

The act: Ingest (L4) — statements come into the store, wording verbatim.  The
seam: "research thread to Aussagewerk" and "Owner to Aussagewerk" (L5).

A record may instead name the statements it was DERIVED from: derived_from, at
least two ids of this store, in the order the derivation reads, and a required
derivation, one or two sentences saying how the conclusion follows.  Such a
record needs no Beleg of its own — its evidence is those statements, written
onto it as derived_from links — and it enters attested under --by OWNER_TOKEN (human-authored entry), proposed under --by agent.  Every
target must be in the store and in the discussable set.  derived_from names
every premise statement used, including synonym, bridge and inference-rule
statements; substantive intermediate conclusions are their own statements and
are linked in the next step.  A Beleg belonging to a named premise is not
copied onto the conclusion; a separate Beleg of the conclusion remains
allowed.  derivation briefly explains that one step.  The door checks
references and a non-empty explanation, not logical sufficiency.

--by agent (the default) enters every record proposed and nothing else; --by
OWNER_TOKEN (the profile's person.owner_token) enters attested, or conjectured where there is no Beleg and none is derived,
and records one ruling per attestation — a row in the rulings table over the database, a line in a
rulings file over the phase-1 files.  A re-found wording enters as a proposed
merge carrying its own Beleg; the same wording on the same spans is a re-read
and is reported, not written.

--status proposed, allowed only together with --by OWNER_TOKEN, enters Owner's statements
proposed instead of attested: entered by him, his sentence, and no ruling row,
so each waits for his ruling like any proposed statement.  A record without a
Beleg, derived_from or supports is refused under it (without --status it would
enter conjectured).  Refused with --by agent, whose entries are proposed
already, and with --answers, whose marked drafts enter attested.  Left out,
nothing changes.

--answers enters what Owner marked on a list at the Werkbank, each draft in its
latest Fassung.  Owner's click on Eintragen on the Kontrollblick is the ordinary
way; this command is for his separate instruction to an agent.  Its dry run
prints the list's state; --write takes that state as --expected-state and
refuses when the list changed since (a newer Fassung, answer, entry or
revision).

Dry run by default.  All or nothing: one refusal stops the whole file.
"""


def register(subparsers) -> argparse.ArgumentParser:
    """Add the ingest command to the door's command line."""
    parser = subparsers.add_parser(
        "ingest",
        help=INGEST_HELP,
        description=INGEST_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "file",
        type=Path,
        help="the ingestion file: JSON Lines, or a harvest note (.md) with exactly "
        "one fenced ```jsonl block",
    )
    parser.add_argument(
        "--by",
        choices=("agent", OWNER()),
        default="agent",
        help=f"whose hand brings the statement: agent (proposed) or {OWNER()} (the "
        "person at the door, the owner or whom --as names: attested, conjectured "
        "without a Beleg). Default: agent",
    )
    parser.add_argument(
        "--status",
        choices=STATUS_CHOICES,
        help="with --by OWNER_TOKEN only: enter Owner's statements proposed instead of attested, "
        "with no ruling row, for his later ruling. Refused with --by agent and with "
        "--answers. Default: the status his hand gives",
    )
    parser.add_argument(
        "--label",
        help="the name of this ingestion in the file name (default: the input file's stem)",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="perform the ingestion; without it nothing is written",
    )
    parser.add_argument(
        "--answers",
        nargs="?",
        const=ANSWERS_BESIDE,
        help="Ingest from a list: enter what Owner marked at the Werkbank, from the "
        "answers file beside the list (or the one named here); takes --by OWNER_TOKEN",
    )
    parser.add_argument(
        "--expected-state",
        help="with --answers --write: the list state the dry run printed, as JSON "
        "(revision, answers, entered, wordings); a list changed since refuses the write",
    )
    parser.add_argument("--json", action="store_true", help="the plan or the result as JSON")
    parser.set_defaults(handler=run)
    return parser
