"""belege — every statement with a Beleg in one document of the Belegwerk.

Which act this realizes: none.  Reading the store is not an act (L4); this
verb writes nothing, migrates nothing and asks the Belegwerk nothing.  Which
seam: L6's "Aussagewerk to Owner and to threads, answers | the door's read
verbs", read by one document instead of by a term or topic.  Its first reader
is the PDF viewer (repository belegwerk-viewer): it opens one paper and marks
every statement whose Beleg lies in it, and it reads the Aussagewerk only
through this door.

The answer (`--json`)::

    {
      "doc_id":        the document asked for,
      "scope":         "discussable" (proposed, attested, corrected,
                       conjectured) or "all" (--all adds parked, rejected),
      "outside_scope": how many statements with a Beleg here the scope left
                       out (0 under --all), so silence is never read as none,
      "statements": [
        {id, text, text_lang, status, kind,
         "belege_here": [
            a passage: {position, text_start, text_end, quote,
                        printed_pages, verified}
          | a table cell: {position, table_index, row_header, column_header,
                           cell_value, printed_pages, verified}],
         "belege_elsewhere": [{doc_id, work, printed_pages}]}
      ]
    }

A statement appears once, however many Belege it has here.  Statements stand
in the order of their first Beleg here: passages by text_start, then table
cells by table index, then by id.  Its Belege here stand in the same order;
its Belege elsewhere in the order the statement carries them.  An
extraction-era Beleg names no document (L6 debt); elsewhere it shows with
doc_id null.  Quotes are never trimmed.

`position` is the Beleg's key in the belege table, the same number
`statement show` prints.  `verified` is what `statement show` shows too: the
verification block stored when the Beleg entered, or null — a stored block,
never a fresh check.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import presenter
from . import store as store_module
from .ingest import shape_of
from .store import DISCUSSABLE, StoreError, id_sort_key

HELP = "read every statement with a Beleg in one document of the Belegwerk"

PASSAGE_FIELDS = ("text_start", "text_end", "quote")

# The table Beleg's record keys and the names this answer gives them: the
# belege table's column names, which is what the viewer was promised.
TABLE_FIELDS = {
    "table": "table_index",
    "row": "row_header",
    "column": "column_header",
    "value": "cell_value",
}


def beleg_order(beleg: dict) -> tuple:
    """Passages by where they start, then table cells by table, then position."""
    if shape_of(beleg) == "table":
        return (1, beleg.get("table") or 0, 0, beleg["position"])
    start = beleg.get("text_start")
    return (0, start if isinstance(start, int) else 0, beleg.get("text_end") or 0, beleg["position"])


def beleg_here(beleg: dict) -> dict:
    """One Beleg in the asked document, in the shape the answer promises."""
    out = {"position": beleg["position"]}
    if shape_of(beleg) == "table":
        for key, name in TABLE_FIELDS.items():
            out[name] = beleg.get(key)
    else:
        for key in PASSAGE_FIELDS:
            out[key] = beleg.get(key)
    out["printed_pages"] = beleg.get("printed_pages") or []
    out["verified"] = beleg.get("verified")
    return out


def beleg_elsewhere(beleg: dict) -> dict:
    return {
        "doc_id": beleg.get("doc_id"),
        "work": beleg.get("work"),
        "printed_pages": beleg.get("printed_pages") or [],
    }


def read_statements_with_belege_in_doc(
    loaded: store_module.Store, doc_id: str, include_all: bool = False
) -> dict:
    """The answer for one document, out of one loaded store."""
    reader = presenter.Reader(loaded)
    found = []
    outside = 0
    for statement in loaded.statements:
        belege = reader.belege(statement)
        here = sorted(
            (beleg for beleg in belege if beleg.get("doc_id") == doc_id), key=beleg_order
        )
        if not here:
            continue
        if not include_all and statement.status not in DISCUSSABLE:
            outside += 1
            continue
        record = statement.record
        found.append(
            (
                beleg_order(here[0]),
                id_sort_key(statement.id),
                {
                    "id": statement.id,
                    "text": statement.text,
                    "text_lang": record.get("text_lang"),
                    "status": record.get("status"),
                    "kind": record.get("kind"),
                    "belege_here": [beleg_here(beleg) for beleg in here],
                    "belege_elsewhere": [
                        beleg_elsewhere(beleg)
                        for beleg in belege
                        if beleg.get("doc_id") != doc_id
                    ],
                },
            )
        )
    found.sort(key=lambda item: (item[0][:3], item[1]))
    return {
        "doc_id": doc_id,
        "scope": "all" if include_all else "discussable",
        "outside_scope": outside,
        "statements": [item[2] for item in found],
    }


def pages(printed: list) -> str:
    printed = [str(page) for page in printed or [] if str(page).strip()]
    return "printed pages " + ", ".join(printed) if printed else "no printed page"


def render_text(answer: dict) -> list[str]:
    statements = answer["statements"]
    scope = "discussable set" if answer["scope"] == "discussable" else "all statuses"
    lines = [f"{answer['doc_id']} · {len(statements)} statements with a Beleg here · {scope}"]
    left_out = answer["outside_scope"]
    if left_out:
        many = "statements" if left_out > 1 else "statement"
        verb = "are" if left_out > 1 else "is"
        lines.append(
            f"{left_out} more {many} with a Beleg here {verb} parked or rejected; --all shows them"
        )
    if not statements:
        lines.append(
            "no statement in this scope has a Beleg in this document: not found in "
            "this store, which says nothing about what the document holds"
        )
    for item in statements:
        lines.append("")
        lines.append(f"{item['id']} · {item['status']} · {item['text']}")
        for beleg in item["belege_here"]:
            if "cell_value" in beleg:
                where = (
                    f"table {beleg['table_index']}, row {beleg['row_header']}, "
                    f"column {beleg['column_header']}"
                )
                said = beleg["cell_value"]
            else:
                where = f"{beleg['text_start']}–{beleg['text_end']}"
                said = beleg["quote"]
            lines.append(f"  here: {where} · {pages(beleg['printed_pages'])} · position {beleg['position']}")
            lines.append(f"        {presenter.trim(str(said or ''))}")
        for beleg in item["belege_elsewhere"]:
            where = beleg["doc_id"] or "no document (extraction era)"
            lines.append(
                f"  elsewhere: {beleg['work'] or 'work not recorded'} · {where} · "
                f"{pages(beleg['printed_pages'])}"
            )
    return lines


def run(args) -> int:
    doc_id = (args.doc or "").strip()
    if not doc_id:
        raise StoreError("--doc needs a document id, e.g. zot_demo_f60b6a")
    loaded = store_module.load_store(Path(args.store))
    loaded.require_unique_ids()
    answer = read_statements_with_belege_in_doc(loaded, doc_id, args.all)
    if args.json:
        print(json.dumps(answer, ensure_ascii=False, indent=1))
        return 0
    for line in render_text(answer):
        print(line)
    return 0


def register(subparsers) -> None:
    parser = subparsers.add_parser("belege", help=HELP, description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--doc", required=True, help="the Belegwerk's document id, e.g. zot_demo_f60b6a"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="add parked and rejected statements to the discussable set",
    )
    parser.add_argument(
        "--json", action="store_true", help="the answer as JSON: doc_id, scope, statements"
    )
    parser.set_defaults(handler=run)
