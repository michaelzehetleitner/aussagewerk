"""link — add a link between two statements already in the store, or remove one.

Owner asked for this verb on 2026-10-01, after a list's entry had carried a
supports link he wanted to replace by another.  Ingest is the act that brings
a statement in *with* its links; nothing until now could change the links of a
statement that was already there.

Two forms, one act each::

    aussagewerk link add <statement-id> <type> <target-id>
    aussagewerk link remove <statement-id> <type> <target-id>

The types are the three information links of schema.json: supports, qualifies,
contradicts.  A link stands on the statement that carries it and points at its
target; reading shows it from both sides, so nothing is ever written onto the
target (L6).  Links are information, never a mechanism: nothing propagates
along one and nothing is defeated by one.

`derived_from` is not changed here.  A derived statement's premises are its
evidence and its derivation names them in order; taking one away or adding one
would leave the explanation speaking of premises the statement no longer has.
A different derivation is a different statement, entered as one.

`add` checks the target the way Ingest checks a supports target: a statement
of this store, in the discussable set, not the statement itself and not a
statement carrying the very same sentence.  A link of the same type to the
same target is reported as present and not written twice; a link of another
type to the same target is refused, because one statement does not both
support and contradict another.  The new row takes the position after the
highest the statement holds.

`remove` takes away the one link of that type to that target.  The gap it
leaves in the positions is not filled, as with `beleg remove`: a position is
half of a primary key, and renumbering would rewrite rows the act was not
asked to touch.

Neither form touches the wording, the status, the Belege or any ruling of
either statement.  Dry run by default; `--write` performs the act; one act is
one transaction and one Dolt commit whose message names it (L6), then the
backup.

Where this stands in the design: like `beleg`, L4 names no act that changes a
record's links, and this module implements what Owner asked for without editing
the level pages.  The narrow reading it keeps to: nothing here writes a
status, nothing deletes a statement, and a derivation stays as entered.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import ingest
from . import store as store_module
from .store import StoreError

# The information links of schema.json's `statement_link_type`, the ones this
# verb changes.  `derived_from` is the fourth value and is not among them.
TYPES = ("supports", "qualifies", "contradicts")


# --- reading ------------------------------------------------------------------


def carried_links(root: Path, statement_id: str) -> list[dict]:
    """The statement's links as rows: position, type, target, in position order.

    Read from the table and not from the loaded record, because the position
    is the row's half of the primary key and the record does not carry it.
    """
    return store_module.dolt_rows(
        root,
        "SELECT " + ", ".join(f"`{c}`" for c in store_module.STATEMENT_LINK_COLUMNS)
        + " FROM `statement_links` WHERE `statement_id` = "
        + store_module.sql_literal(statement_id)
        + " ORDER BY `position`",
        store_module.STATEMENT_LINK_COLUMNS,
    )


def carried_lines(carried: list) -> list[str]:
    """What the statement holds, for a refusal that could not find a link."""
    return [
        f"    position {row['position']}: {row['type']} {row['target_id']}"
        for row in carried
    ] or ["    (none)"]


def describe(statement) -> dict:
    """The few facts of a statement a report names: id, status, wording."""
    return {"id": statement.id, "status": statement.status, "text": statement.text}


# --- the checks ---------------------------------------------------------------


def type_refusal(link_type: str) -> list[str]:
    if link_type == store_module.DERIVED_FROM:
        return [
            "derived_from is not changed by this verb: a derived statement's "
            "premises are its evidence and its derivation names them; a "
            "different derivation is a different statement, entered as one"
        ]
    if link_type not in TYPES:
        return [f"{link_type!r} is no link type this verb changes; one of {', '.join(TYPES)}"]
    return []


def target_refusals(statement, target, link_type: str, target_id: str) -> list[str]:
    """Every refusal the target of an `add` earns, as Ingest checks a supports target."""
    if target is None:
        return [f"{target_id!r} is no statement of this store"]
    if target.id == statement.id:
        return [f"{statement.id} cannot {link_type} itself"]
    if not target.discussable:
        return [
            f"{target.id} has status {target.status!r} — parked and rejected "
            "statements are out of the discussable set and are no link target"
        ]
    if ingest.normalise_text(target.text) == ingest.normalise_text(statement.text):
        return [f"{target.id} carries this very sentence"]
    return []


# --- the payload and its report ----------------------------------------------


def payload_of(form, statement_id, link_type, target_id, refusals, *, statement=None,
               target=None, action=None, position=None, carried=None,
               written=False, commit=None, reason=None) -> dict:
    return {
        "act": f"link {form}",
        "statement": statement,
        "type": link_type,
        "target": target,
        "statement_id": statement_id,
        "target_id": target_id,
        "action": action,
        "position": position,
        "links_before": [
            {"position": row["position"], "type": row["type"], "target": row["target_id"]}
            for row in (carried or [])
        ],
        "reason": reason,
        "written": written,
        "refusals": refusals,
        "commit": commit,
    }


def render(payload: dict) -> list[str]:
    head = (
        f"{payload['act']} · {payload['statement_id']} {payload['type']} "
        f"{payload['target_id']}"
    )
    lines = [head + (f" · {payload['action']}" if payload["action"] else "")]
    for key in ("statement", "target"):
        found = payload.get(key)
        if found:
            lines.append(f"  {found['id']} · {found['status']} · {found['text']}")
    if payload["position"] is not None:
        lines.append(f"  position {payload['position']}")
    if payload["links_before"]:
        lines.append(f"  links of {payload['statement_id']} before the act:")
        lines.extend(
            f"    position {row['position']}: {row['type']} {row['target']}"
            for row in payload["links_before"]
        )
    if payload["reason"]:
        lines.append(f"  reason: {payload['reason']}")
    if payload["refusals"]:
        lines.append("  refused:")
        lines.extend(f"    {refusal}" for refusal in payload["refusals"])
    if payload["written"]:
        commit = payload.get("commit") or {}
        lines.append(
            f"  one commit: {(commit.get('commit_hash') or '')[:12]} · "
            f"{commit.get('message') or ''}"
        )
    return lines


def finish(args, payload: dict, tail: str | None, code: int) -> int:
    """Print the plan or the result, as JSON or as the report, and hand back the code."""
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return code
    print("\n".join(render(payload)))
    if tail:
        print()
        print(tail)
    return code


def commit_message(form: str, statement_id: str, link_type: str, target_id: str,
                   reason: str | None) -> str:
    message = f"link {form}: {statement_id} {link_type} {target_id}"
    return message + (f" · {reason}" if reason else "")


# --- the shared start of both forms -------------------------------------------


def opened(args, form: str):
    """The store, the statement and its links, or the payload of a refusal."""
    root = Path(args.store)
    if store_module.choose_backend(root) != "dolt":
        raise StoreError("changing a link is available only for the database store")
    reason = (args.reason or "").strip() or None
    refusals = type_refusal(args.type)
    store = store_module.load_store(root)
    store.require_unique_ids()
    statement = store.by_id.get(args.statement)
    if statement is None:
        refusals.append(f"{args.statement!r} is no statement of this store")
    if refusals:
        return None, payload_of(
            form, args.statement, args.type, args.target, refusals,
            statement=describe(statement) if statement else None, reason=reason,
        )
    return (root, store, statement, carried_links(root, statement.id), reason), None


# --- add ----------------------------------------------------------------------


def run_add(args) -> int:
    """Add one link from a statement to a target, in one act."""
    state, refused = opened(args, "add")
    if refused is not None:
        return finish(args, refused, "Nothing was written.", 1)
    root, store, statement, carried, reason = state
    target = store.by_id.get(args.target)

    def payload(refusals, **more):
        return payload_of(
            "add", statement.id, args.type, args.target, refusals,
            statement=describe(statement),
            target=describe(target) if target else None,
            carried=carried, reason=reason, **more,
        )

    refusals = target_refusals(statement, target, args.type, args.target)
    same_target = [row for row in carried if row["target_id"] == args.target]
    if not refusals and any(row["type"] == args.type for row in same_target):
        present = next(row for row in same_target if row["type"] == args.type)
        return finish(
            args,
            payload([], action="present", position=present["position"]),
            f"Nothing to write; {statement.id} {args.type} {args.target} is there already.",
            0,
        )
    if not refusals and same_target:
        refusals.append(
            f"{statement.id} is linked to {args.target} already as "
            f"{same_target[0]['type']}; one statement does not stand to another in "
            "two ways — remove that link first if it is to change"
        )
    if refusals:
        return finish(args, payload(refusals), "Nothing was written.", 1)

    position = max((row["position"] for row in carried), default=-1) + 1
    if not args.write:
        return finish(
            args,
            payload([], action="add", position=position),
            "DRY RUN — nothing written. Re-run with --write to add the link.",
            0,
        )

    store_module.ensure_statement_link_table(root)
    script = "\n".join(
        store_module.insert_statements(
            "statement_links",
            store_module.STATEMENT_LINK_COLUMNS,
            [
                {
                    "statement_id": statement.id,
                    "position": position,
                    "type": args.type,
                    "target_id": args.target,
                }
            ],
        )
    )
    message = commit_message("add", statement.id, args.type, args.target, reason)
    commit = store_module.dolt_act(root, script, message)
    return finish(
        args,
        payload([], action="add", position=position, written=True, commit=commit),
        None,
        0,
    )


# --- remove -------------------------------------------------------------------


def run_remove(args) -> int:
    """Remove one link of one type to one target from a statement, in one act."""
    state, refused = opened(args, "remove")
    if refused is not None:
        return finish(args, refused, "Nothing was written.", 1)
    root, store, statement, carried, reason = state
    target = store.by_id.get(args.target)

    def payload(refusals, **more):
        return payload_of(
            "remove", statement.id, args.type, args.target, refusals,
            statement=describe(statement),
            target=describe(target) if target else None,
            carried=carried, reason=reason, **more,
        )

    matches = [
        row for row in carried
        if row["type"] == args.type and row["target_id"] == args.target
    ]
    if not matches:
        refusal = (
            f"{statement.id} carries no {args.type} link to {args.target}. It carries:\n"
            + "\n".join(carried_lines(carried))
        )
        return finish(args, payload([refusal]), "Nothing was written.", 1)

    found = matches[0]
    if not args.write:
        return finish(
            args,
            payload([], action="remove", position=found["position"]),
            "DRY RUN — nothing written. Re-run with --write to remove the link.",
            0,
        )

    script = store_module.delete_sql(
        "statement_links", {"statement_id": statement.id, "position": found["position"]}
    )
    message = commit_message("remove", statement.id, args.type, args.target, reason)
    commit = store_module.dolt_act(root, script, message)
    return finish(
        args,
        payload([], action="remove", position=found["position"], written=True,
                commit=commit),
        None,
        0,
    )


# --- the command line ---------------------------------------------------------


HELP = "add a link between two statements already in the store, or remove one"

DESCRIPTION = """\
Add a supports, qualifies or contradicts link to a statement that is already in
the store, or take one away.

Ingest brings a statement in with its links.  This verb is for a link that is
to change afterwards — a support Owner wants replaced by another, say.  The link
stands on the statement that carries it; reading shows it from both sides, and
nothing is written onto the target.  derived_from is not changed here: a
derivation's premises and its explanation belong together.

Neither form changes a wording, a status, a Beleg or a ruling.  Dry run by
default; one act is one transaction and one commit, then the backup.
"""

ADD_DESCRIPTION = """\
Add one link from a statement to a target.

The target must be a statement of this store in the discussable set (proposed,
attested, corrected, conjectured), not the statement itself and not one with
the very same sentence.  A link of the same type to the same target is
reported as present and not written again; a link of another type to the same
target is refused — remove that one first if it is to change.
"""

REMOVE_DESCRIPTION = """\
Remove the one link of the given type from a statement to a target.

A link that is not there is refused with the list of the links the statement
does carry.
"""


def add_arguments(parser) -> None:
    parser.add_argument("statement", help="the id of the statement that carries the link, e.g. S-854")
    parser.add_argument("type", help=f"the link type: {', '.join(TYPES)}")
    parser.add_argument("target", help="the id of the statement the link points at, e.g. S-21")
    parser.add_argument("--reason", help="a short reason, appended to the commit message")
    parser.add_argument("--write", action="store_true", help="perform the act; dry run otherwise")
    parser.add_argument("--json", action="store_true", help="the plan or result as JSON")


def register(subparsers) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "link",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    forms = parser.add_subparsers(dest="form", required=True)

    add = forms.add_parser(
        "add",
        help="add one link from a statement to a target",
        description=ADD_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_arguments(add)
    add.set_defaults(handler=run_add)

    remove = forms.add_parser(
        "remove",
        help="remove one link from a statement to a target",
        description=REMOVE_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_arguments(remove)
    remove.set_defaults(handler=run_remove)
    return parser
