"""origin — complete the research provenance of proposed statements.

This is the narrow door act Owner approved on 2026-09-07 after a harvest had
already entered: append research-question context to ``origin`` without
changing the statement, its status, its Belege, or any ruling field.

The input is JSON Lines, one object per statement::

    {"id": "S-1", "append": "Questions F1, F3 (...)"}

Only proposed statements may be changed.  The old value survives both as the
prefix of the new value and in Dolt history.  The whole file is checked before
one transaction and one commit; dry run is the default.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import store as store_module
from .store import StoreError

RECORD_KEYS = ("id", "append")


def inspect_rows(store, rows: list, source: Path) -> tuple[list[dict], list[str]]:
    """Return planned changes and every refusal, without changing the store."""
    planned: list[dict] = []
    refusals: list[str] = []
    seen: dict[str, int] = {}

    if not rows:
        return [], [f"{source.name}: no origin records"]

    for line, row in enumerate(rows, 1):
        where = f"{source.name}:{line}"
        if not isinstance(row, dict):
            refusals.append(f"{where}: not an object")
            continue
        keys = set(row)
        if keys != set(RECORD_KEYS):
            missing = [key for key in RECORD_KEYS if key not in keys]
            extra = sorted(keys - set(RECORD_KEYS))
            details = []
            if missing:
                details.append("missing " + ", ".join(missing))
            if extra:
                details.append("unknown " + ", ".join(extra))
            refusals.append(f"{where}: " + "; ".join(details))
            continue

        rid, addition = row["id"], row["append"]
        if not isinstance(rid, str) or not rid.strip() or rid != rid.strip():
            refusals.append(f"{where}: id must be a non-empty string without edge whitespace")
            continue
        if rid in seen:
            refusals.append(
                f"{rid}: two origin records in one file (lines {seen[rid]} and {line})"
            )
            continue
        seen[rid] = line
        if (
            not isinstance(addition, str)
            or not addition.strip()
            or addition != addition.strip()
        ):
            refusals.append(
                f"{where}: append must be a non-empty string without edge whitespace"
            )
            continue

        statement = store.by_id.get(rid)
        if statement is None:
            refusals.append(f"{rid}: no statement in this store")
            continue
        if statement.status != "proposed":
            refusals.append(
                f"{rid}: status is {statement.status!r}; origin completion is limited "
                "to proposed statements"
            )
            continue

        before = statement.record.get("origin")
        if before is not None and not isinstance(before, str):
            refusals.append(f"{rid}: existing origin is not text")
            continue
        unchanged = bool(before and addition in before)
        after = before if unchanged else (before + "; " + addition if before else addition)
        planned.append(
            {
                "id": rid,
                "before": before,
                "append": addition,
                "after": after,
                "action": "unchanged" if unchanged else "append",
            }
        )

    return planned, refusals


def result_payload(source: Path, planned: list, refusals: list, written=False, commit=None):
    return {
        "act": "origin",
        "input": str(source),
        "written": written,
        "records": planned,
        "refusals": refusals,
        "commit": commit,
    }


def render(payload: dict) -> list[str]:
    lines = [
        f"origin · {len(payload['records'])} records · "
        f"{sum(row['action'] == 'append' for row in payload['records'])} to append"
    ]
    for row in payload["records"]:
        lines.append(f"  {row['id']:<10} {row['action']}")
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


def run(args) -> int:
    """Check the whole file, then append every requested origin in one act."""
    root, source = Path(args.store), Path(args.file)
    if store_module.choose_backend(root) != "dolt":
        raise StoreError("origin completion is available only for the database store")

    store = store_module.load_store(root)
    store.require_unique_ids()
    rows = store_module.read_jsonl(source)
    planned, refusals = inspect_rows(store, rows, source)
    payload = result_payload(source, planned, refusals)

    if refusals:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=1))
        else:
            print("\n".join(render(payload)))
            print("\nThe file is refused whole; nothing was written.")
        return 1

    changes = [row for row in planned if row["action"] == "append"]
    if not changes:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=1))
        else:
            print("\n".join(render(payload)))
            print("\nNothing to write; every addition is already present in origin.")
        return 0

    if not args.write:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=1))
        else:
            print("\n".join(render(payload)))
            print("\nDRY RUN — nothing written. Re-run with --write to append the origins.")
        return 0

    script = "\n".join(
        store_module.update_sql(
            "statements",
            {"origin": row["after"]},
            {"id": row["id"], "status": "proposed"},
        )
        for row in changes
    )
    message = f"origin: {len(changes)} proposed statements from {source.name}"
    commit = store_module.dolt_act(root, script, message)
    payload = result_payload(source, planned, [], written=True, commit=commit)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("\n".join(render(payload)))
    return 0


HELP = "append research-question context to proposed statements' origin"

DESCRIPTION = """\
Append provenance text to the origin field of existing proposed statements.

The input is JSON Lines with exactly two keys per row: id and append.  The
existing origin is preserved as the prefix, and Dolt history preserves its
earlier value.  No statement wording, status, Beleg, or ruling field changes.

Dry run by default.  All or nothing: an unknown id, a duplicate id, a status
other than proposed, or a malformed row refuses the whole file.
"""


def register(subparsers) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "origin",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("file", type=Path, help="JSON Lines: one {id, append} row per statement")
    parser.add_argument("--write", action="store_true", help="perform the act; dry run otherwise")
    parser.add_argument("--json", action="store_true", help="the plan or result as JSON")
    parser.set_defaults(handler=run)
    return parser
