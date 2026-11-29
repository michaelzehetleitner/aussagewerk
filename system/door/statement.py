"""One statement already in the store: read it, or change it in a small way.

``show`` is a read, not an act (L4): the full statement object of
door/presenter.py for one exact id or several, with every statement an
explicit stored link names as a compact preview, each link read from this
statement's side, and its whole chain named.  For one id it is the same
answer as ``derivation <id> --depth 0``; ``--depth`` expands the linked
statements, along every link type and in both directions.  Several ids are
one answer, their roots in the order given: one store read for all of them.
An id no statement has is reported, never a refusal of the call: in JSON it
stands in roots and nodes with ``available`` false and gets the first
warning; in text it gets its own line (door/presenter.py says the shape).

``belege`` is a read too: for each id given, the wording in bold and under it
every Beleg with its quote untrimmed, nothing else.  It is the view for
reading a statement against its sources; ``--md`` and ``--html`` write the
same as a page into tmp/ (door/belege_view.py).  An id no statement has gets
its own bold line in the text, and a line on stderr beside the pages, which
leave it out; the call still answers for the others.

``note`` changes the mutable record note.  It never rewrites a sitting note:
those are part of append-only rulings.  ``attest`` is Owner's direct ruling on an
existing proposed statement; it writes the ruling and the derived status in
one transaction so replay remains complete.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import belege_view, domains, index, presenter
from . import store as store_module
from .store import RULING_COLUMNS, SITTING_COLUMNS, StoreError


HELP = "show statements, change a record note, or attest a proposed statement"


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def get_statement(root: Path, statement_id: str):
    store = store_module.load_store(root)
    store.require_unique_ids()
    found = store.by_id.get(statement_id)
    if found is None:
        raise StoreError(f"no statement {statement_id!r} in this store")
    return found


def require_database(root: Path) -> None:
    """Statement mutations belong to the database-backed door only."""
    if not store_module.has_database(root):
        raise StoreError(
            f"statement mutations require the Dolt database at "
            f"{store_module.database_dir(root)}"
        )


def show(args) -> int:
    """Each statement as the full statement object; linked statements as previews."""
    loaded = store_module.load_store(Path(args.store))
    loaded.require_unique_ids()
    answer = presenter.statements_answer(loaded, args.ids, args.depth)
    if args.json:
        print(presenter.dumps(answer, args.full))
        return 0
    if args.depth > 0:
        roots = answer["roots"]
        if len(roots) == 1:
            print(f"{roots[0]} and the statements its links name · link depth {args.depth}")
        else:
            print(
                f"{', '.join(roots)} and the statements their links name · "
                f"link depth {args.depth}"
            )
        print()
    for number, node in enumerate(answer["nodes"]):
        if number:
            print()
        for line in presenter.render_node(node, args.full, depth=args.depth):
            print(line)
    for line in presenter.render_warnings(answer):
        print(line)
    return 0


def bold(text: str) -> str:
    """Bold on a terminal; Markdown bold where the output is read elsewhere."""
    if sys.stdout.isatty():
        return f"\033[1m{text}\033[0m"
    return f"**{text}**"


def belege(args) -> int:
    """Each statement in bold, then every Beleg with its quote untrimmed."""
    loaded = store_module.load_store(Path(args.store))
    loaded.require_unique_ids()
    reader = presenter.Reader(loaded)
    nodes = [reader.answer([sid], 0)["nodes"][0] for sid in args.ids]
    if args.md or args.html:
        for node in nodes:
            if not node["available"]:
                print(
                    f"aussagewerk: {presenter.unknown_id_warning(node['id'])}; "
                    "not on the page",
                    file=sys.stderr,
                )
        known = [node for node in nodes if node["available"]]
        if not known:
            return 0
        for path in belege_view.write_pages(
            known, Path(args.out), args.md, args.html, context=args.context,
            domain=domains.of_store(Path(args.store)),
        ):
            print(path)
        return 0
    for number, node in enumerate(nodes):
        if number:
            print()
        if not node["available"]:
            print(bold(presenter.unknown_id_warning(node["id"])))
            continue
        print(bold(f"{node['id']} ({node['status']}): {node['text']}"))
        if not node["belege"]:
            derived = " — derived, see: derivation " + node["id"] if node.get("derivation") else ""
            print(f"  no Beleg{derived}")
        for beleg in node["belege"]:
            for line in presenter.render_beleg(beleg, full=True):
                print(line)
    return 0


def given_note(args) -> str:
    if args.file is not None:
        try:
            note = Path(args.file).read_text(encoding="utf-8")
        except OSError as error:
            raise StoreError(f"cannot read note {args.file}: {error}") from error
    else:
        note = args.text
    if not isinstance(note, str) or not note.strip():
        raise StoreError("a record note must contain text")
    return note


def note(args) -> int:
    """Replace the mutable record note, preserving prior values in Dolt history."""
    root = Path(args.store)
    require_database(root)
    item = get_statement(root, args.id)
    text = given_note(args)
    before = item.record.get("note")
    if before == text:
        raise StoreError(f"{item.id}: the record note already has exactly this text")
    if args.write:
        store_module.dolt_act(
            root,
            store_module.update_sql("statements", {"agent_note": text}, {"id": item.id}),
            f"statement note: {item.id} changed by {args.by}",
        )
    print(f"{item.id} · {item.status} · record note {'changed' if before else 'set'} by {args.by}")
    print(text)
    if not args.write:
        print("dry run · pass --write to change the record note")
    return 0


def door_sitting(moment: str) -> str:
    return f"door_{moment[:10]}"


def next_ruling_position(root: Path, sitting: str) -> int:
    found = store_module.dolt_rows(
        root,
        "SELECT COALESCE(MAX(`position`), 0) AS `top` FROM `rulings` WHERE `sitting` = "
        + store_module.sql_literal(sitting),
        ("top",),
    )
    return int(found[0]["top"] or 0) + 1 if found else 1


def attest(args) -> int:
    """Owner directly attests one proposed statement, with an append-only ruling."""
    root = Path(args.store)
    require_database(root)
    item = get_statement(root, args.id)
    if item.status != "proposed":
        raise StoreError(
            f"{item.id}: direct attestation requires status 'proposed', not {item.status!r}"
        )
    when = stamp()
    sitting = door_sitting(when)
    note_text = args.note if isinstance(args.note, str) and args.note.strip() else None
    status_note = f"Owner {when[:10]}, {sitting}: ja."
    if note_text:
        status_note += " Notiz in der Ruling-Zeile."
    ruling = {
        "sitting": sitting,
        "position": next_ruling_position(root, sitting),
        "statement_id": item.id,
        "response": "ja",
        "note": note_text,
        "grund": None,
        "corrected_text": None,
        "relevance_override": None,
        "ts": when,
        "applied_at": when,
    }
    sitting_row = {
        "name": sitting,
        "rulings_file": None,
        "task_file": None,
        "kind": "door",
        "served": None,
        "imported_at": None,
        "applied_at": when,
    }
    parts = [
        store_module.update_sql(
            "statements", {"status": "attested", "status_note": status_note}, {"id": item.id}
        ),
        store_module.upsert_sql(
            "sittings", SITTING_COLUMNS, [sitting_row], ("kind", "applied_at")
        ),
        *store_module.insert_statements("rulings", RULING_COLUMNS, [ruling]),
    ]
    if args.write:
        store_module.ensure_ruling_columns(root)
        store_module.ensure_sitting_columns(root)
        store_module.dolt_act(
            root,
            "\n".join(parts),
            f"attest: {item.id} by Owner at the door",
        )
    print(f"{item.id} · proposed -> attested · Owner at the door · ruling {sitting}")
    if note_text:
        print("note: " + note_text)
    if not args.write:
        print("dry run · pass --write to attest")
    return 0


def add_write(parser) -> None:
    parser.add_argument("--write", action="store_true", help="write after the dry run")


def register(subparsers) -> None:
    parser = subparsers.add_parser("statement", help=HELP)
    actions = parser.add_subparsers(dest="statement_action", required=True)

    show_parser = actions.add_parser(
        "show",
        help="read one statement or several: for one id the same answer as "
        "derivation <id> --depth 0; an id no statement has is reported, not refused",
    )
    show_parser.add_argument(
        "ids", nargs="+", metavar="id", help="the exact ids of the statements, in reading order"
    )
    show_parser.add_argument(
        "--depth",
        type=presenter.nonnegative_depth,
        default=0,
        help="link steps to expand into full statement objects, along every link "
        "type and in both directions; 0 shows linked statements as previews "
        "only (default: 0)",
    )
    show_parser.add_argument("--full", action="store_true", help="print recorded quotes untrimmed")
    show_parser.add_argument(
        "--json",
        action="store_true",
        help="the answer as JSON: roots, depth, nodes, edges, warnings",
    )
    show_parser.set_defaults(handler=show)

    belege_parser = actions.add_parser(
        "belege",
        help="read statements against their sources: each wording in bold, "
        "every Beleg under it with its quote untrimmed",
    )
    belege_parser.add_argument("ids", nargs="+", help="the exact ids of the statements")
    belege_parser.add_argument(
        "--md", action="store_true", help="write the page as Markdown into --out and print its path"
    )
    belege_parser.add_argument(
        "--html", action="store_true", help="write the page as HTML into --out and print its path"
    )
    belege_parser.add_argument(
        "--out",
        default=str(index.repository_root() / "tmp"),
        help="directory for --md and --html (default: the repository's tmp/)",
    )
    belege_parser.add_argument(
        "--context",
        type=presenter.nonnegative_depth,
        default=3,
        help="for --md and --html: sentences of context before and after each "
        "passage, read from the Belegwerk, with the quote checked by cite(); "
        "0 for none (default: 3)",
    )
    belege_parser.set_defaults(handler=belege)

    note_parser = actions.add_parser("note", help="set or replace the mutable record note")
    note_parser.add_argument("id")
    source = note_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text", help="the note, verbatim")
    source.add_argument("--file", type=Path, help="UTF-8 file containing the note verbatim")
    note_parser.add_argument("--by", choices=("agent", store_module.owner_token()), required=True)
    add_write(note_parser)
    note_parser.set_defaults(handler=note)

    attest_parser = actions.add_parser(
        "attest", help="Owner directly changes one proposed statement to attested"
    )
    attest_parser.add_argument("id")
    attest_parser.add_argument("--by", choices=(store_module.owner_token(),), required=True)
    attest_parser.add_argument("--note", help="optional append-only ruling note")
    add_write(attest_parser)
    attest_parser.set_defaults(handler=attest)
