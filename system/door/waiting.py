"""waiting — what waits in the waiting room, read as it is written.

Which act this realizes: none.  Reading is not an act (L4): this verb writes
nothing, moves nothing, migrates nothing, asks the Belegwerk nothing and
verifies nothing.  What it reads is not the store either: the waiting room,
`<store>/waiting/`, is where harvested statements wait for Owner's say-so, and
it is not part of the database (L2, L6).  Its first reader is the Beleg
viewer (repository beleg-viewer), which shows the Belege of what waits there
in the PDFs so Owner can weigh them before he says ingest, and which checks
every quote itself.

Five kinds of file wait there, told apart by their name:

  harvest_note    a .md note: the thread's prose and one fenced ```jsonl
                  block in the ingestion format (door/ingest.py); only the
                  block's lines are records
  ingestion_file  any other .jsonl file: every line is an ingestion record
  beleg_add       a .jsonl file whose name starts with `beleg-add-`: every
                  line is one Beleg for a statement already in the store (the
                  input of `beleg add`); the name carries the statement's id,
                  as in beleg-add-s-456-20260915.jsonl
  answers         a .jsonl file whose name ends in `.answers.jsonl`: Owner's
                  answers on the list of the same stem, one line per mark,
                  written by the Werkbank (door/lists.py)
  wordings        a .jsonl file whose name ends in `.wordings.jsonl`: the
                  later Fassungen of the drafts of the list of the same stem,
                  one line each, written only by `waiting reword`
                  (door/waiting_wordings.py); `ingest` takes no such file

Anything else there is listed as `other` and read no further.

`waiting list --json`::

    {"waiting_room": "waiting",
     "notes": [{"name", "kind", "title", "records", "unreadable",
                "statement_ids", "problems"}]}

`waiting show <note> --json`::

    {"name", "kind", "title", "statement_ids", "problems",
     "records": [{"line", "record", "problems", "text"}]}

`name` is the file name in the waiting room, and what `show` takes (the name
without its suffix will do where only one file has it).  `title` is a note's
first level-1 Markdown heading outside a fenced block, or its first heading
of any level where it has none; null for the other kinds.
`records` in the list counts the lines read as records, `unreadable` those
of them that are no JSON object.  `statement_ids` is null except for a
beleg-add file: there it is every id its name carries that is a statement of
this store, in the order of the name (s-456 and s456 both read S-456; a name
part that is no statement's id, such as a date, is left out).  `problems`
are the file's own: no block, more than one, a block never closed, no
records, a beleg-add name that names no statement of this store.

In `show`, each record is `{"line", "record", "problems", "text"}`: the line
number in the file on disk; the record exactly as written, parsed and not
changed, or null where the line is no JSON object; the problems of that line
("not JSON (…)", "not an object — one record per line"); and `text`, the
line itself, only where `record` is null.  Records stand in file order, and
blank lines are no records.  A note with two blocks shows the records of
both and says in `problems` that ingest refuses it.

Nothing here checks what `ingest` or `beleg add` check before they act — the
format's keys, the terms, the Belegwerk — and a record with no problem here
is not thereby one the door would take.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import presenter
from . import store as store_module
from .ingest import BLOCK_TAG, FENCE, NOTE_SUFFIX, WAITING, jsonl_blocks
from .lists import ANSWERS_SUFFIX
from .store import StoreError
from .waiting_wordings import WORDINGS_SUFFIX

HELP = "prepare lists for the Werkbank, or read what waits in the waiting room"

HARVEST_NOTE = "harvest_note"
INGESTION_FILE = "ingestion_file"
BELEG_ADD = "beleg_add"
ANSWERS = "answers"
WORDINGS = "wordings"
OTHER = "other"

JSONL_SUFFIX = ".jsonl"
BELEG_ADD_PREFIX = "beleg-add-"

KIND_WORDS = {
    HARVEST_NOTE: "harvest note",
    INGESTION_FILE: "ingestion file",
    BELEG_ADD: "Beleg file for beleg add",
    ANSWERS: "Owner's answers on a list, from the Werkbank",
    WORDINGS: "later Fassungen of a list's drafts, from waiting reword",
    OTHER: "not a file the door reads",
}

HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$")
TITLE = re.compile(r"^[ \t]{0,3}#[ \t]")
# One part of a beleg-add name: a prefix that ends in a letter or digit and
# a number, joined (s456) or apart (s-456, q4-026).
ID_PREFIX_PART = re.compile(r"[a-z][a-z0-9]*")
NUMBER_PART = re.compile(r"[0-9]+")
JOINED_ID_PART = re.compile(r"([a-z]+)([0-9]+)")
DATE_SUFFIX = re.compile(r"-[0-9]{8}$")


# --- the room ---------------------------------------------------------------


def waiting_room(root: Path) -> Path:
    return Path(root) / WAITING


def kind_of(path: Path) -> str:
    suffix = path.suffix.casefold()
    if suffix == NOTE_SUFFIX:
        return HARVEST_NOTE
    if path.name.endswith(ANSWERS_SUFFIX):
        return ANSWERS
    if path.name.endswith(WORDINGS_SUFFIX):
        return WORDINGS
    if suffix == JSONL_SUFFIX:
        return BELEG_ADD if path.name.casefold().startswith(BELEG_ADD_PREFIX) else INGESTION_FILE
    return OTHER


def notes_in(root: Path) -> list[Path]:
    """Every file in the waiting room, by name; hidden files are no notes."""
    room = waiting_room(root)
    if not room.is_dir():
        return []
    return sorted(
        (path for path in room.iterdir() if path.is_file() and not path.name.startswith(".")),
        key=lambda path: path.name,
    )


def find_note(root: Path, name: str) -> Path:
    """The note called `name`: its file name, or its name without the suffix."""
    if not name or Path(name).name != name or name in (".", ".."):
        raise StoreError(
            f"{name!r}: a note is named by its file name in the waiting room, "
            "without a directory"
        )
    notes = notes_in(root)
    for path in notes:
        if path.name == name:
            return path
    by_stem = [path for path in notes if path.stem == name]
    if len(by_stem) == 1:
        return by_stem[0]
    if len(by_stem) > 1:
        raise StoreError(
            f"{name!r} is the name of {len(by_stem)} notes: "
            + ", ".join(path.name for path in by_stem)
            + " — give the whole file name"
        )
    raise StoreError(f"no note {name!r} in the waiting room ({waiting_room(root)})")


# --- one note ---------------------------------------------------------------


def title_of(text: str) -> str | None:
    """The note's first level-1 heading outside a fenced block, else its first heading."""
    fence = None
    first = None
    for line in text.splitlines():
        match = FENCE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
                continue
            heading = HEADING.match(line)
            if heading:
                if TITLE.match(line):
                    return heading.group(1)
                first = first or heading.group(1)
            continue
        if match and not match.group(2) and match.group(1)[0] == fence[0] and len(
            match.group(1)
        ) >= len(fence):
            fence = None
    return first


def candidate_ids(name: str) -> list[str]:
    """The statement ids a beleg-add file's name may carry, in the name's order."""
    stem = Path(name).stem.casefold()
    if stem.startswith(BELEG_ADD_PREFIX):
        stem = stem[len(BELEG_ADD_PREFIX):]
    stem = DATE_SUFFIX.sub("", stem)
    parts = [part for part in stem.split("-") if part]
    found: list[str] = []
    at = 0
    while at < len(parts):
        part = parts[at]
        if (
            ID_PREFIX_PART.fullmatch(part)
            and at + 1 < len(parts)
            and NUMBER_PART.fullmatch(parts[at + 1])
        ):
            found.append(f"{part.upper()}-{parts[at + 1]}")
            at += 2
            continue
        joined = JOINED_ID_PART.fullmatch(part)
        if joined:
            found.append(f"{joined.group(1).upper()}-{joined.group(2)}")
        at += 1
    return list(dict.fromkeys(found))


def statements_there(root: Path, candidates: list[str]) -> set:
    """Which of `candidates` are statements of this store: one read, no act."""
    if not candidates:
        return set()
    root = Path(root)
    if store_module.choose_backend(root) == "dolt":
        rows = store_module.dolt_rows(
            root,
            "SELECT `id` FROM `statements` WHERE `id` IN ("
            + ", ".join(store_module.sql_literal(c) for c in candidates)
            + ")",
            ("id",),
        )
        return {row["id"] for row in rows}
    return set(candidates) & set(store_module.load_store(root).by_id)


def record_lines(path: Path, kind: str) -> tuple[list, list[str], str | None]:
    """(line number, line) for every line read as a record; file problems; title."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return [], [f"cannot read the file: {error}"], None
    if kind == OTHER:
        return [], [
            "neither a harvest note (.md) nor a JSON Lines file (.jsonl); "
            "nothing in it is read"
        ], None
    if kind != HARVEST_NOTE:
        return list(enumerate(text.splitlines(), 1)), [], None
    title = title_of(text)
    try:
        blocks, opens = jsonl_blocks(text)
    except StoreError as error:
        return [], [str(error)], title
    if not blocks:
        return [], [f"no ```{BLOCK_TAG} block: nothing in this note is a record"], title
    problems = []
    if len(blocks) > 1:
        problems.append(
            f"{len(blocks)} ```{BLOCK_TAG} blocks (opened on lines "
            + ", ".join(str(number) for number in opens)
            + "); ingest takes a note with exactly one"
        )
    return [line for block in blocks for line in block], problems, title


def read_record(number: int, line: str) -> dict:
    try:
        record = json.loads(line)
    except json.JSONDecodeError as error:
        return {"line": number, "record": None, "problems": [f"not JSON ({error})"], "text": line}
    if not isinstance(record, dict):
        return {
            "line": number,
            "record": None,
            "problems": ["not an object — one record per line"],
            "text": line,
        }
    return {"line": number, "record": record, "problems": [], "text": None}


def read_note(root: Path, path: Path, known: set | None = None) -> dict:
    """One note, whole: the `show` answer.  `known` spares the store a read per note."""
    kind = kind_of(path)
    lines, problems, title = record_lines(path, kind)
    records = [read_record(number, line) for number, line in lines if line.strip()]
    if kind != OTHER and not records and not problems:
        problems.append("no records")
    statement_ids = None
    if kind == BELEG_ADD:
        candidates = candidate_ids(path.name)
        there = known if known is not None else statements_there(root, candidates)
        statement_ids = [sid for sid in candidates if sid in there]
        if not statement_ids:
            problems.append(
                "the file name names no statement of this store"
                + (f" (read from it: {', '.join(candidates)})" if candidates else "")
            )
    return {
        "name": path.name,
        "kind": kind,
        "title": title,
        "statement_ids": statement_ids,
        "problems": problems,
        "records": records,
    }


def read_waiting_room(root: Path) -> dict:
    """Every note in the waiting room, counted: the `list` answer."""
    notes = notes_in(root)
    candidates = [
        sid for path in notes if kind_of(path) == BELEG_ADD for sid in candidate_ids(path.name)
    ]
    known = statements_there(root, list(dict.fromkeys(candidates)))
    out = []
    for path in notes:
        note = read_note(root, path, known)
        out.append(
            {
                "name": note["name"],
                "kind": note["kind"],
                "title": note["title"],
                "records": len(note["records"]),
                "unreadable": sum(1 for record in note["records"] if record["record"] is None),
                "statement_ids": note["statement_ids"],
                "problems": note["problems"],
            }
        )
    return {"waiting_room": WAITING, "notes": out}


# --- text -------------------------------------------------------------------


def count_words(records: int, unreadable: int) -> str:
    words = f"{records} record" + ("" if records == 1 else "s")
    if unreadable:
        words += f", {unreadable} unreadable"
    return words


def render_list(answer: dict, root: Path) -> list[str]:
    notes = answer["notes"]
    lines = [f"{len(notes)} files in the waiting room ({waiting_room(root)})"]
    if not notes:
        lines.append("nothing waits there")
    for note in notes:
        head = f"{note['name']} · {KIND_WORDS[note['kind']]}"
        if note["kind"] != OTHER:
            head += " · " + count_words(note["records"], note["unreadable"])
        if note["statement_ids"]:
            head += " · for " + ", ".join(note["statement_ids"])
        lines.append("")
        lines.append(head)
        if note["title"]:
            lines.append(f"  {note['title']}")
        for problem in note["problems"]:
            lines.append(f"  problem: {problem}")
    return lines


def render_beleg(beleg, full: bool) -> list[str]:
    if not isinstance(beleg, dict):
        return [f"    Beleg: {json.dumps(beleg, ensure_ascii=False)}"]
    doc = beleg.get("doc_id") or "no document"
    if "table" in beleg or "value" in beleg:
        where = f"table {beleg.get('table')}, row {beleg.get('row')}, column {beleg.get('column')}"
        said = beleg.get("value")
    else:
        where = f"{beleg.get('text_start')}–{beleg.get('text_end')}"
        said = beleg.get("quote")
    pages = beleg.get("printed_pages")
    head = f"    Beleg {doc} @ {where}"
    if pages:
        head += " · printed pages " + ", ".join(str(page) for page in pages)
    said = str(said or "")
    return [head, "      " + (said if full else presenter.trim(said))]


def render_note(answer: dict, full: bool) -> list[str]:
    head = f"{answer['name']} · {KIND_WORDS[answer['kind']]}"
    if answer["kind"] != OTHER:
        unreadable = sum(1 for record in answer["records"] if record["record"] is None)
        head += " · " + count_words(len(answer["records"]), unreadable)
    lines = [head]
    if answer["title"]:
        lines.append(f"  {answer['title']}")
    if answer["statement_ids"]:
        lines.append("  for " + ", ".join(answer["statement_ids"]))
    for problem in answer["problems"]:
        lines.append(f"  problem: {problem}")
    lines.append("  read as written; nothing here is checked against the Belegwerk")
    for item in answer["records"]:
        lines.append("")
        record = item["record"]
        if record is None:
            lines.append(f"line {item['line']} · " + "; ".join(item["problems"]))
            lines.append("    " + (item["text"] if full else presenter.trim(item["text"])))
            continue
        if answer["kind"] == BELEG_ADD:
            lines.append(f"line {item['line']}")
            lines += render_beleg(record, full)
            continue
        lines.append(f"line {item['line']} · {record.get('text')}")
        belege = record.get("belege")
        for beleg in belege if isinstance(belege, list) else [belege]:
            lines += render_beleg(beleg, full)
    return lines


# --- the command ------------------------------------------------------------


def run_list(args) -> int:
    root = Path(args.store)
    answer = read_waiting_room(root)
    if args.json:
        print(json.dumps(answer, ensure_ascii=False, indent=1))
        return 0
    for line in render_list(answer, root):
        print(line)
    return 0


def run_show(args) -> int:
    root = Path(args.store)
    answer = read_note(root, find_note(root, args.note))
    if args.json:
        print(json.dumps(answer, ensure_ascii=False, indent=1))
        return 0
    for line in render_note(answer, args.full):
        print(line)
    return 0


def register(subparsers) -> None:
    parser = subparsers.add_parser("waiting", help=HELP, description=HELP)
    forms = parser.add_subparsers(dest="waiting_form", required=True)

    listing = forms.add_parser(
        "list", help="every file in the waiting room: kind, title, records, problems"
    )
    listing.add_argument("--json", action="store_true", help="the answer as JSON")
    listing.set_defaults(handler=run_list)

    show = forms.add_parser(
        "show", help="one note's records exactly as written, with their line numbers"
    )
    show.add_argument(
        "note", help="the file name in the waiting room, or that name without its suffix"
    )
    show.add_argument("--full", action="store_true", help="print quotes untrimmed")
    show.add_argument("--json", action="store_true", help="the answer as JSON")
    show.set_defaults(handler=run_show)

    from .waiting_commands import register_waiting_commands

    register_waiting_commands(forms)
