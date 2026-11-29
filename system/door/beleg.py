"""beleg — attach a Beleg to a statement that is already in the store, or detach one.

Owner asked for this verb on 2026-09-10.  Ingest is the act that brings a
statement in *with* its Belege; nothing until now could put a Beleg on a
statement that was already there, and a harvest that finds a second passage
for a sentence the store already holds had nowhere to put it.

Two forms, one act each::

    aussagewerk beleg add <statement-id> <file>       one Beleg per JSON line
    aussagewerk beleg remove <statement-id> <locator> one Beleg, by its locator

`add` takes exactly the Beleg shape the ingestion format uses — a passage
(doc_id, text_start, text_end, quote, optional printed_pages and work) or a
table cell (doc_id, table, row, column, value) — and every one of them is
re-verified through the Belegwerk before it is written, by the same functions
Ingest uses: cite() for a passage, table() for a cell, papers() for a work the
file left out.  An old locator is never trusted (L4, L5).  A Beleg already on
the statement, on the same spans or the same cell, is reported as present and
not written a second time.  All or nothing: one refusal refuses the file.

`remove` detaches one Beleg, named by the locator this module prints for it:
`<doc_id>@<text_start>:<text_end>` for a passage, `<doc_id>@table:<index>:
<row>:<column>` for a cell.  The locator is matched against the statement's
own Belege, so nothing has to be parsed out of it and a refusal can say what
the statement actually carries.

Neither form touches the statement's wording or its status, and neither writes
a ruling.  What both maintain is `no_support_found`, the field Ingest sets
from exactly this question — true where a statement carries no Beleg.

Dry run by default; `--write` performs the act; one act is one transaction and
one Dolt commit whose message names it (L6).

Where this stands in the design: L4 names no act that changes the Belege of a
record — see the report of 2026-09-10 — and this module implements what Owner
asked for without editing the level pages.  The narrow reading it keeps to:
nothing here writes a status, nothing deletes a statement, and every Beleg
that enters is re-verified.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import domains, ingest
from . import store as store_module
from .store import StoreError

# The design's rule for a statement without a Beleg: L2 and L4 say a statement
# carries one or more, and the one case the pages sanction is Owner's own
# conjecture, which wears `conjectured` (L4 rule 6, Open 1 closed in the
# schema).  So emptying a statement asks for --allow-empty, and on any other
# status the report says which sentence of the design that leaves behind.
EMPTY_STATUS = "conjectured"


# --- the locator ------------------------------------------------------------


def locator_of(beleg: dict) -> str | None:
    """How one Beleg is named on the command line, or None for an unnameable one.

    The two shapes get the two forms.  An extraction-era Beleg is neither: it
    carries a file and an anchor instead of a Belegwerk locator, and there is nothing to
    address it by until it is re-anchored.
    """
    shape = ingest.shape_of(beleg)
    if shape == "table":
        return (
            f"{beleg.get('doc_id')}@table:{beleg.get('table')}:"
            f"{beleg.get('row')}:{beleg.get('column')}"
        )
    if shape == "passage":
        return f"{beleg.get('doc_id')}@{beleg.get('text_start')}:{beleg.get('text_end')}"
    return None


def carried_belege(root: Path, statement_id: str) -> list[dict]:
    """The statement's Belege as rows: the position, the Beleg, its locator.

    Read from the table and not from the loaded record, because the position
    is the row's half of the primary key and the record does not carry it.
    """
    rows = store_module.dolt_rows(
        root,
        "SELECT " + ", ".join(f"`{c}`" for c in store_module.BELEG_COLUMNS)
        + " FROM `belege` WHERE `statement_id` = "
        + store_module.sql_literal(statement_id)
        + " ORDER BY `position`",
        store_module.BELEG_COLUMNS,
    )
    out = []
    for row in rows:
        beleg = store_module.beleg_from_row(row)
        out.append(
            {
                "position": row["position"],
                "beleg": beleg,
                "locator": locator_of(beleg),
                "spans": ingest.spans_of(beleg),
            }
        )
    return out


# --- add --------------------------------------------------------------------


def written_beleg(given: dict, report: dict) -> dict:
    """The Beleg as it goes into the store — the shape Ingest writes.

    In the shape's own key order, the work and the printed pages as the
    Belegwerk gave them, the verification block and the badges of this run.
    Built the same way `ingest.build_record` builds it, so a Beleg attached
    later is a row like a Beleg that came in with its statement.
    """
    out: dict = {}
    for key in ingest.SHAPE_KEYS[report["shape"]]:
        if key == "work":
            out["work"] = report["work"]
        elif key == "printed_pages":
            out["printed_pages"] = report["printed_pages"] or []
        elif key in given:
            out[key] = given[key]
    out["verified"] = report["block"]
    if report["badges"]:
        out["badges"] = list(report["badges"])
    return out


def inspect_belege(
    rows: list, source: Path, carried: list, belegwerk, moment, domain: str = "research"
) -> tuple:
    """Return what would be attached and every refusal, changing nothing.

    Two passes in one loop: the shape and the duplicates are decided on the
    file alone, and only a Beleg that is neither malformed nor already there
    reaches the Belegwerk.  `belegwerk` is a callable, so a file whose every
    line is already on the statement never opens a door at all.
    """
    planned: list[dict] = []
    refusals: list[str] = []
    if not rows:
        return [], [f"{source.name}: no Belege"]

    here = {row["spans"]: row for row in carried}
    seen: dict = {}
    cache: dict = {}
    for line, given in enumerate(rows, 1):
        where = f"{source.name}:{line}"
        problems = ingest.check_beleg(given, line, 1, where=where)
        if problems:
            refusals.extend(problems)
            continue

        spans = ingest.spans_of(given)
        if spans in seen:
            refusals.append(
                f"{where}: the same Beleg as line {seen[spans]} of this file — "
                "one act attaches a Beleg once"
            )
            continue
        seen[spans] = line

        if spans in here:
            planned.append(
                {
                    "line": line,
                    "locator": locator_of(given),
                    "action": "present",
                    "position": here[spans]["position"],
                    "beleg": None,
                }
            )
            continue

        door, trace = belegwerk()
        report = ingest.verify_beleg(door, trace, given, moment)
        if not report["verified"]:
            refusals.append(f"{where}: {locator_of(given)} — {report['reason']}")
            continue
        if not report.get("work"):
            paper = (
                ingest.paper_of(door, trace, report.get("doc_id"), cache)
                if report.get("doc_id")
                else None
            )
            if paper is None:
                refusals.append(
                    f"{where}: no work given and the Belegwerk names no paper for "
                    f"{report.get('doc_id')!r} — give work, or check the doc_id"
                )
                continue
            report["work"] = ingest.work_from_paper(paper, domain)

        planned.append(
            {
                "line": line,
                "locator": locator_of(given),
                "action": "attach",
                "position": None,
                "beleg": written_beleg(given, report),
            }
        )
    return planned, refusals


def add_payload(statement_id, source, planned, refusals, carried, trace=None,
                written=False, commit=None, no_support_found=None) -> dict:
    return {
        "act": "beleg add",
        "statement": statement_id,
        "input": str(source),
        "trace": trace,
        "carried": len(carried),
        "written": written,
        "belege": [
            {key: row[key] for key in ("line", "locator", "action", "position")}
            for row in planned
        ],
        "no_support_found": no_support_found,
        "refusals": refusals,
        "commit": commit,
    }


def add_script(statement, planned, carried) -> tuple[str, int]:
    """The SQL of one `beleg add`, and how many Belege it attaches.

    The new rows take the positions after the highest the statement holds.  A
    gap left by an earlier `remove` is not filled: a position is half of a
    primary key, not an order Owner reads, and renumbering would rewrite rows
    this act was not asked to touch.
    """
    to_attach = [row for row in planned if row["action"] == "attach"]
    top = max((row["position"] for row in carried), default=-1)
    rows = [
        store_module.beleg_row_from_record(statement.id, top + 1 + offset, row["beleg"])
        for offset, row in enumerate(to_attach)
    ]
    parts = store_module.insert_statements("belege", store_module.BELEG_COLUMNS, rows)
    # The field Ingest keeps by exactly this question: true where the
    # statement carries no Beleg.  It was true while the statement had none.
    if not carried and store_module.as_bool(statement.record.get("no_support_found")):
        parts.append(
            store_module.update_sql(
                "statements", {"no_support_found": False}, {"id": statement.id}
            )
        )
    return "\n".join(parts), len(to_attach)


def run_add(args, door=None) -> int:
    """Re-verify every Beleg in the file and attach the new ones in one act."""
    root, source = Path(args.store), Path(args.file)
    if store_module.choose_backend(root) != "dolt":
        raise StoreError("attaching a Beleg is available only for the database store")

    store = store_module.load_store(root)
    store.require_unique_ids()
    statement = store.by_id.get(args.statement)
    if statement is None:
        return finish(
            args,
            add_payload(args.statement, source, [], [f"{args.statement}: no statement in this store"], []),
            render_add,
            "Nothing was written.",
            1,
        )

    carried = carried_belege(root, statement.id)
    rows = store_module.read_jsonl(source)
    moment = ingest.now()

    # The Belegwerk is opened the first time a line really has to be verified,
    # and never for a file whose every Beleg is already on the statement.
    holder = {"door": door, "trace": None}

    def belegwerk():
        if holder["trace"] is None:
            holder["door"], holder["trace"] = ingest.open_belegwerk(holder["door"])
        return holder["door"], holder["trace"]

    planned, refusals = inspect_belege(
        rows, source, carried, belegwerk, moment, domains.of_store(root)
    )
    trace = holder["trace"]

    if refusals:
        payload = add_payload(statement.id, source, planned, refusals, carried, trace)
        return finish(
            args, payload, render_add,
            "The file is refused whole; nothing was written.", 1,
        )

    if not any(row["action"] == "attach" for row in planned):
        payload = add_payload(statement.id, source, planned, [], carried, trace)
        return finish(
            args, payload, render_add,
            f"Nothing to write; every Beleg is already on {statement.id}.", 0,
        )

    if not args.write:
        payload = add_payload(statement.id, source, planned, [], carried, trace)
        return finish(
            args, payload, render_add,
            "DRY RUN — nothing written. Re-run with --write to attach the Belege.", 0,
        )

    store_module.ensure_beleg_columns(root)
    script, count = add_script(statement, planned, carried)
    message = (
        f"beleg add: {count} Belege on {statement.id} from {source.name} "
        f"· trace {trace or 'none'}"
    )
    commit = store_module.dolt_act(root, script, message)
    payload = add_payload(
        statement.id, source, planned, [], carried, trace,
        written=True, commit=commit,
        no_support_found=False if not carried else None,
    )
    return finish(args, payload, render_add, None, 0)


def render_add(payload: dict) -> list[str]:
    attached = sum(row["action"] == "attach" for row in payload["belege"])
    lines = [
        f"beleg add · {payload['statement']} · {len(payload['belege'])} Belege · "
        f"{attached} to attach · {payload['carried']} carried already"
    ]
    for row in payload["belege"]:
        lines.append(f"  {row['action']:<8} {row['locator']}")
    if payload["no_support_found"] is False:
        lines.append("  no_support_found: true → false (the statement had no Beleg)")
    if payload["refusals"]:
        lines.append("  refused:")
        lines.extend(f"    {refusal}" for refusal in payload["refusals"])
    return lines + commit_line(payload)


# --- remove -----------------------------------------------------------------


def remove_payload(statement_id, locator, refusals, found=None, remaining=None,
                   allow_empty=False, written=False, commit=None,
                   no_support_found=None) -> dict:
    return {
        "act": "beleg remove",
        "statement": statement_id,
        "locator": locator,
        "position": None if found is None else found["position"],
        "remaining": remaining,
        "allow_empty": allow_empty,
        "written": written,
        "no_support_found": no_support_found,
        "refusals": refusals,
        "commit": commit,
    }


def carried_lines(carried: list) -> list[str]:
    """What the statement holds, for a refusal that could not match a locator."""
    out = []
    for row in carried:
        if row["locator"] is None:
            out.append(
                f"    position {row['position']}: an extraction-era Beleg, no locator "
                "until it is re-anchored (L6 debt)"
            )
        else:
            out.append(f"    position {row['position']}: {row['locator']}")
    return out or ["    (none)"]


def run_remove(args) -> int:
    """Detach one Beleg from one statement, in one act."""
    root = Path(args.store)
    if store_module.choose_backend(root) != "dolt":
        raise StoreError("detaching a Beleg is available only for the database store")

    store = store_module.load_store(root)
    store.require_unique_ids()
    statement = store.by_id.get(args.statement)
    if statement is None:
        return finish(
            args,
            remove_payload(args.statement, args.locator,
                           [f"{args.statement}: no statement in this store"]),
            render_remove, "Nothing was written.", 1,
        )

    carried = carried_belege(root, statement.id)
    matches = [row for row in carried if row["locator"] == args.locator]
    if not matches:
        refusal = (
            f"{statement.id} carries no Beleg at {args.locator!r}. It carries:\n"
            + "\n".join(carried_lines(carried))
        )
        return finish(
            args, remove_payload(statement.id, args.locator, [refusal]),
            render_remove, "Nothing was written.", 1,
        )
    if len(matches) > 1:  # the primary key makes this impossible; said anyway
        return finish(
            args,
            remove_payload(
                statement.id, args.locator,
                [f"{args.locator} names {len(matches)} Belege of {statement.id}"],
            ),
            render_remove, "Nothing was written.", 1,
        )

    found = matches[0]
    remaining = len(carried) - 1
    if remaining == 0 and not args.allow_empty:
        refusal = (
            f"{args.locator} is the last Beleg of {statement.id} (status "
            f"{statement.status!r}), and a statement carries one or more (L2, L4). "
            f"The one case the design allows without a Beleg is a statement Owner holds "
            f"himself, status {EMPTY_STATUS!r}. Re-run with --allow-empty if that is "
            "what Owner asked for."
        )
        return finish(
            args,
            remove_payload(statement.id, args.locator, [refusal], found, remaining,
                           args.allow_empty),
            render_remove, "Nothing was written.", 1,
        )

    if not args.write:
        return finish(
            args,
            remove_payload(statement.id, args.locator, [], found, remaining,
                           args.allow_empty),
            render_remove,
            "DRY RUN — nothing written. Re-run with --write to detach the Beleg.", 0,
        )

    parts = [
        store_module.delete_sql(
            "belege", {"statement_id": statement.id, "position": found["position"]}
        )
    ]
    empties = remaining == 0
    if empties and not store_module.as_bool(statement.record.get("no_support_found")):
        parts.append(
            store_module.update_sql(
                "statements", {"no_support_found": True}, {"id": statement.id}
            )
        )
    message = f"beleg remove: {args.locator} from {statement.id} · {remaining} left"
    commit = store_module.dolt_act(root, "\n".join(parts), message)
    return finish(
        args,
        remove_payload(statement.id, args.locator, [], found, remaining,
                       args.allow_empty, written=True, commit=commit,
                       no_support_found=True if empties else None),
        render_remove, None, 0,
    )


def render_remove(payload: dict) -> list[str]:
    lines = [
        f"beleg remove · {payload['statement']} · {payload['locator']} · "
        f"{payload['remaining']} Belege left"
        if payload["remaining"] is not None
        else f"beleg remove · {payload['statement']} · {payload['locator']}"
    ]
    if payload["position"] is not None:
        lines.append(f"  position {payload['position']}")
    if payload["no_support_found"] is True:
        lines.append("  no_support_found: → true (the statement carries no Beleg now)")
    if payload["remaining"] == 0 and payload["allow_empty"] and not payload["refusals"]:
        lines.append(
            f"  --allow-empty: the statement is left without a Beleg, which the design "
            f"sanctions only for status {EMPTY_STATUS!r}"
        )
    if payload["refusals"]:
        lines.append("  refused:")
        lines.extend(f"    {refusal}" for refusal in payload["refusals"])
    return lines + commit_line(payload)


# --- shared output ----------------------------------------------------------


def commit_line(payload: dict) -> list[str]:
    if not payload["written"]:
        return []
    commit = payload.get("commit") or {}
    return [
        f"  one commit: {(commit.get('commit_hash') or '')[:12]} · "
        f"{commit.get('message') or ''}"
    ]


def finish(args, payload: dict, render, tail: str | None, code: int) -> int:
    """Print the plan or the result, as JSON or as the report, and hand back the code."""
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return code
    print("\n".join(render(payload)))
    if tail:
        print()
        print(tail)
    return code


# --- the command line -------------------------------------------------------


HELP = "attach a Beleg to a statement already in the store, or detach one"

DESCRIPTION = """\
Put a Beleg on a statement that is already in the store, or take one off.

Ingest brings a statement in with its Belege.  This verb is for the Belege a
later harvest finds for a sentence the store already holds, and for the one a
re-check shows does not belong there.  Neither form changes the statement's
wording, its status, or any ruling field.

Dry run by default; one act is one transaction and one commit.
"""

ADD_HELP = "attach Belege from a JSON Lines file to one statement"

ADD_DESCRIPTION = """\
Attach one or more Belege to an existing statement.

The input is JSON Lines, one Beleg per line, in the shape the ingestion format
uses: a passage carries doc_id, text_start, text_end, quote, and optionally
printed_pages and work; a table cell carries doc_id, table, row, column, value,
and optionally printed_pages and work.

Every Beleg is re-verified through the Belegwerk before it is written — cite()
for a passage, table() for a cell — and an old locator is never trusted.  The
printed pages come from the Belegwerk; a work the file leaves out is derived
through papers().  A Beleg already on the statement, on the same spans or the
same cell, is reported as present and not written again.

All or nothing: one malformed Beleg, one that does not verify, or an unknown
statement id refuses the whole file.
"""

REMOVE_HELP = "detach one Beleg from one statement, by its locator"

REMOVE_DESCRIPTION = """\
Detach one Beleg from a statement.

The locator is the one this verb prints for a Beleg:

  <doc_id>@<text_start>:<text_end>          a passage
  <doc_id>@table:<index>:<row>:<column>     a table cell

It is matched against the Belege the statement carries, and a locator that
matches none is refused with the list of the ones that would.

A statement carries one or more Belege (L2, L4); the one case the design
allows without one is a statement Owner holds himself, status 'conjectured'.  So
removing the last Beleg is refused unless --allow-empty says that is meant.
The status is not changed either way.
"""


def register(subparsers) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "beleg",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    forms = parser.add_subparsers(dest="form", required=True)

    add = forms.add_parser(
        "add",
        help=ADD_HELP,
        description=ADD_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add.add_argument("statement", help="the id of the statement to attach to, e.g. S-42")
    add.add_argument("file", type=Path, help="JSON Lines: one Beleg per line")
    add.add_argument("--write", action="store_true", help="perform the act; dry run otherwise")
    add.add_argument("--json", action="store_true", help="the plan or result as JSON")
    add.set_defaults(handler=run_add)

    remove = forms.add_parser(
        "remove",
        help=REMOVE_HELP,
        description=REMOVE_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    remove.add_argument("statement", help="the id of the statement to detach from")
    remove.add_argument(
        "locator",
        help="<doc_id>@<start>:<end>, or <doc_id>@table:<index>:<row>:<column>",
    )
    remove.add_argument(
        "--allow-empty",
        action="store_true",
        help="allow the last Beleg to go, leaving the statement without one",
    )
    remove.add_argument("--write", action="store_true", help="perform the act; dry run otherwise")
    remove.add_argument("--json", action="store_true", help="the plan or result as JSON")
    remove.set_defaults(handler=run_remove)
    return parser
