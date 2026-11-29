"""notes — show me the notes.

Which act this realizes: the read that "Deal with a note" begins with (L4).
Dealing with a note is a conversation Owner starts; showing the notes is a read
and changes nothing.  Which seam: L5's "Aussagewerk to Owner, to research
threads" — the notes on the statements.

A note stays on its statement (L2, L4): it is never paraphrased and never
moved off the record it was left on.  So every note is shown joined with the
statement it belongs to — its wording and its current status — and a note
whose statement cannot be found in any home file is reported, not dropped.

Two kinds of note reach the screen:

  sitting note  Owner's note from a rulings file, with the sitting, the response
                and the timestamp it was made under
  record note   the `note` and `status_note` fields on the statement itself

--history is the third thing a statement can be asked for here: every wording
it has had.  L6 gives earlier wordings no column — they are in the store's
own history — so that flag is a query over it, each wording shown with the
act that ended it.

The default lists the sitting notes and, under each, the record notes of the
same statement.  --records lists every record note in the store; there are
about a thousand of them, most written by the harvesting agent rather than by
Owner, and putting them in front of the sitting notes would bury the notes that
came out of a ruling.
"""

from __future__ import annotations

import argparse
import json

from . import store as store_module
from .store import Store, StoreError, id_sort_key

RECORD_NOTE_FIELDS = ("note", "status_note")

HELP = "show the notes Owner left while ruling, on their statements"
DESCRIPTION = """\
Show the notes.  Every note from every sitting's rulings file, joined with
the statement it was left on: its wording, its current status and its home
file.  A note whose statement is in no home file is reported, not hidden.

The act: the read that "Deal with a note" begins with (L4).  Dealing with a
note is a conversation Owner starts; what follows are Ingest, Rule, Apply or a
change request.  Showing the notes changes nothing.
The seam: "Aussagewerk to Owner, to research threads" (L5).

--id X --history adds, under the notes, every wording X has had.  Earlier
wordings are kept in no column: L6 puts "every earlier wording of a
statement" in the store's own history, so this reads the history.
"""


def record_notes(store: Store, statement_id: str) -> list[dict]:
    """The note fields sitting on the record itself."""
    statement = store.by_id.get(statement_id)
    if statement is None:
        return []
    out = []
    for field in RECORD_NOTE_FIELDS:
        value = statement.record.get(field)
        if isinstance(value, str) and value.strip():
            out.append(
                {
                    "kind": "record note",
                    "id": statement_id,
                    "field": field,
                    "note": value,
                    "home": statement.home,
                    "status": statement.status,
                    "text": statement.text,
                }
            )
    return out


def sitting_notes(store: Store, run: str | None = None, statement_id: str | None = None) -> list[dict]:
    """Every note Owner left in a sitting, joined with its statement.

    `found` is false when the id is in no home file; the entry is kept and
    marked, because a note that lost its statement is a fact about the store.
    """
    out = []
    for ruling in store_module.load_rulings(store.root):
        if run is not None and ruling["_run"] != run:
            continue
        rid = ruling.get("id")
        if statement_id is not None and rid != statement_id:
            continue
        note = ruling.get("note")
        if not isinstance(note, str) or not note.strip():
            continue
        statement = store.by_id.get(rid)
        out.append(
            {
                "kind": "sitting note",
                "id": rid,
                "run": ruling["_run"],
                "file": ruling["_file"],
                "response": ruling.get("response"),
                "ts": ruling.get("ts"),
                "note": note,
                "found": statement is not None,
                "home": statement.home if statement else None,
                "status": statement.status if statement else None,
                "text": statement.text if statement else None,
            }
        )
    return out


def all_record_notes(store: Store, statement_id: str | None = None) -> list[dict]:
    out = []
    for statement in sorted(store.statements, key=lambda s: (s.home, id_sort_key(s.id))):
        if statement_id is not None and statement.id != statement_id:
            continue
        out += record_notes(store, statement.id)
    return out


def known_runs(store: Store) -> list[str]:
    return [store_module.run_name(path) for path in store_module.rulings_files(store.root)]


def history(store: Store, statement_id: str) -> list[dict]:
    """Every wording this statement has had, newest last.

    L6 gives earlier wordings no column: "every earlier wording of a
    statement … the store's own history".  So this is a query, not a field.
    A record that was corrected before the store moved into the database
    carries its pre-move wording in `text_original`, and that one is shown
    with the history rather than instead of it.
    """
    statement = store.by_id.get(statement_id)
    if statement is None:
        raise StoreError(f"no statement {statement_id!r} in this store")
    out = store_module.wordings(store.root, statement_id)
    original = statement.record.get("text_original")
    # A record corrected before the store moved has its earlier wording in
    # text_original and in no commit; one corrected since has it in both, and
    # then the history is the whole answer.
    if (
        isinstance(original, str)
        and original.strip()
        and original != statement.text
        and not any(entry["text"] == original for entry in out)
    ):
        out.insert(
            0,
            {
                "text": original,
                "commit_hash": None,
                "commit_date": None,
                "message": "before the store moved into the database (text_original)",
            },
        )
    return out


# --- rendering --------------------------------------------------------------


def indent(text: str, prefix: str) -> list[str]:
    return [prefix + line for line in (text or "").splitlines()] or [prefix]


def render_sitting_note(entry: dict) -> list[str]:
    where = (
        f"{entry['home']} · {entry['status']}"
        if entry["found"]
        else "NOT FOUND in any home file"
    )
    lines = [f"{entry['id']} · {entry['response']} · {entry['ts']} · [{where}]"]
    if entry["found"]:
        lines.append("    statement:")
        lines += indent((entry["text"] or "").rstrip(), "      ")
    else:
        lines.append("    statement: not in this store — the note has lost its record")
    lines.append("    note:")
    lines += indent(entry["note"].rstrip(), "      ")
    return lines


def render_record_note(entry: dict, prefix: str = "  ") -> list[str]:
    lines = [f"{prefix}record note ({entry['field']}) on {entry['id']} · {entry['status']}"]
    lines += indent(entry["note"].rstrip(), prefix + "  ")
    return lines


def render_notes_of_one(sittings: list[dict], records: list[dict], statement_id: str) -> list[str]:
    """Every note on one statement: the sitting notes, then the record notes.

    What --history prints above the wordings.  A statement can have no note at
    all and still have a history, so "no notes" is a line here and not a stop.
    """
    lines: list[str] = []
    current = None
    for entry in sittings:
        if entry["run"] != current:
            current = entry["run"]
            lines.append(f"=== sitting {current} · {entry['file']}")
        lines += render_sitting_note(entry)
        lines.append("")
    for entry in records:
        lines += render_record_note(entry, prefix="  ")
        lines.append("")
    while lines and not lines[-1]:
        lines.pop()
    return lines or [f"no notes on {statement_id}"]


def render_history(store: Store, statement_id: str, entries: list[dict]) -> list[str]:
    """The wordings, oldest first, each under the commit that wrote it."""
    statement = store.by_id[statement_id]
    lines = [
        f"{statement_id} · {statement.status} · {statement.home} · "
        f"{len(entries)} wording{'' if len(entries) == 1 else 's'}"
    ]
    for entry in entries:
        lines.append("")
        lines.append(f"  {entry['commit_date'] or '—'}  {entry['message']}")
        lines += indent((entry["text"] or "").rstrip(), "    ")
    if len(entries) == 1:
        lines.append("")
        lines.append(
            "one wording: this statement has not been corrected since the store "
            "began keeping its history."
        )
    return lines


# --- the command ------------------------------------------------------------


def register(subparsers) -> None:
    """Add the notes command to the door's command line."""
    parser = subparsers.add_parser(
        "notes",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--run", help="only this sitting, e.g. batch_02")
    parser.add_argument("--id", help="only the notes on this statement")
    parser.add_argument(
        "--records",
        action="store_true",
        help="list every note and status_note sitting on the records instead",
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="with --id: after the notes, every wording this statement has had, "
        "oldest first, each with the date and the act that wrote it. Earlier "
        "wordings have no column anywhere — L6 keeps 'every earlier wording of a "
        "statement' in the store's own history — so this reads the history. Only "
        "over the database; over the phase-1 files it says so and stops.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="the note entries as JSON; with --history one object, the notes under "
        "'notes' and the wordings under 'history'",
    )
    parser.set_defaults(handler=run)


def run(args) -> int:
    store = store_module.load_store(args.store)
    store.require_unique_ids()

    if args.run and args.records:
        raise StoreError(
            "a record note carries no sitting — --run and --records do not combine"
        )

    wanted_run = None
    if args.run:
        runs = known_runs(store)
        wanted_run = args.run[len("rulings_"):] if args.run.startswith("rulings_") else args.run
        if wanted_run.endswith(".jsonl"):
            wanted_run = wanted_run[: -len(".jsonl")]
        if wanted_run not in runs:
            raise StoreError(
                f"no sitting {args.run!r} in this store. Sittings: " + ", ".join(runs)
            )

    if getattr(args, "history", False):
        if not args.id:
            raise StoreError("--history reads one statement's wordings; give --id")
        # The history is read BEFORE anything is printed: over the phase-1
        # files it refuses, and then the notes must not already be on the
        # screen with the wordings missing under them.
        wordings = history(store, args.id)
        sittings = sitting_notes(store, run=wanted_run, statement_id=args.id)
        records = record_notes(store, args.id)
        if args.json:
            print(
                json.dumps(
                    {"id": args.id, "notes": sittings + records, "history": wordings},
                    ensure_ascii=False,
                    indent=1,
                )
            )
            return 0
        for line in render_notes_of_one(sittings, records, args.id):
            print(line)
        print()
        for line in render_history(store, args.id, wordings):
            print(line)
        return 0

    if args.records:
        entries = all_record_notes(store, args.id)
    else:
        entries = sitting_notes(store, run=wanted_run, statement_id=args.id)

    if args.json:
        payload = list(entries)
        if not args.records:
            for entry in list(entries):
                payload += record_notes(store, entry["id"])
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0

    if not entries:
        # No sitting note on this id does not mean no note: the record itself
        # may carry one, and a note stays on its statement (L2).
        fallback = record_notes(store, args.id) if args.id and not args.records else []
        for entry in fallback:
            for line in render_record_note(entry, prefix="  "):
                print(line)
        if fallback:
            print()
            print(f"no note from a sitting on {args.id} · {len(fallback)} record notes")
        else:
            print("no notes" + (f" for {args.id}" if args.id else ""))
        return 0

    if args.records:
        current = None
        for entry in entries:
            if entry["home"] != current:
                current = entry["home"]
                print(f"--- {current}")
            for line in render_record_note(entry, prefix="  "):
                print(line)
            print()
        print(f"{len(entries)} record notes")
        return 0

    current = None
    missing = 0
    for entry in entries:
        if entry["run"] != current:
            current = entry["run"]
            print(f"=== sitting {current} · {entry['file']}")
        for line in render_sitting_note(entry):
            print(line)
        for record_note in record_notes(store, entry["id"]):
            for line in render_record_note(record_note, prefix="    "):
                print(line)
        if not entry["found"]:
            missing += 1
        print()

    total_record_notes = len(all_record_notes(store))
    sittings = len({e["run"] for e in entries})
    print(
        f"{len(entries)} notes from {sittings} sitting{'' if sittings == 1 else 's'}"
        + (f" · {missing} without a statement in this store" if missing else "")
    )
    print(
        f"{total_record_notes} record notes sit on the statements themselves "
        f"(note / status_note); see them with: notes --records"
    )
    return 0
