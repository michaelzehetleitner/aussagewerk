"""apply — Owner's rulings reach the records.

Which act this realizes: Apply (L4).  Owner says apply after a sitting; the
door takes that sitting's rulings file, whole, and writes his verdict onto
each judged record where it lies.  This is the only path by which a status
other than proposed enters the store, besides Owner's own entry (L5, "the
single seam for truth").

Which seam: "annotator to Aussagewerk" (L5) — the sitting's rulings file,
append-only, one per sitting (L6).

The rubric's map, schema.json's ruling_map and nothing else:

    ja           -> attested
    korrigieren  -> corrected; Owner's wording replaces the sentence and every
                    superseded wording is kept
    fehler_a     -> rejected, repair 'sentence'
    fehler_b     -> rejected, repair 'beleg'
    verwerfen    -> rejected, no repair; the ruling's grund says why, and a
                    verwerfen without one is refused
    park         -> parked, relevance from the ruling or 'niedrig'
    skip         -> stays proposed, marked seen

A ruling's `grund` — free text, Owner's reason for the verdict — is carried onto
the statement and into the rulings row whatever the response, and required
only for verwerfen .  It is not the note: the note is Owner's, on
the statement, about anything; the grund is why this verdict fell.

Four things this command refuses, and one it is careful about.

*Whole and exactly once* (L4 rule 4).  Every refusal is collected before
anything is written and refuses the whole file: two rulings on one id, a
response outside the rubric, a judged id with no home record, korrigieren
without a corrected text, an id that lives only in a derived draw pool, one
id claimed by two home files, and a run some record already lists as
applied.  Nothing is applied halfway.

*A note stays on its statement* (L2, L4).  Owner's note is appended to the
statement it was left on, verbatim, with the sitting and the response it
travelled with.  The older design that lifted notes into a routing file is
withdrawn: it moved a note off its record, which is the one thing the level
pages forbid.

*Every earlier wording survives.*  A correction replaces the sentence and
appends the superseded one to the record, so a statement corrected in two
sittings has both earlier wordings, each tied to the run that ended it.
text_original keeps its old meaning for anything that already reads it, but
it is written only when the record has none: the first wording is not
overwritten by the second.

*Owner's wording is not touched beyond whitespace.*  Whitespace-only
normalisation is his standing permission (2026-08-31); anything a
normaliser would change beyond it is logged and refused unless
--accept-normalisation is given.  Today no rule here reaches a word, so the
guard never fires; it is there so that the day one does, Owner sees it first.

DRY RUN BY DEFAULT.  The one time a ruling was applied by hand it hit 157
records instead of 34, because the rule was derived from four examples.

TWO BACKENDS, ONE ACT.  Over the phase-1 files each home file is rewritten
whole.  Over the database the whole apply is one transaction and one commit,
"so a partial apply cannot happen" (L6): the rulings rows are stamped
applied, each judged statement is updated in the columns its response
decides, a multi-line correction's siblings are inserted with the Belege they
share, and the sitting's row records the hand-over.  A second apply is
refused from the table rather than from the records: the sitting carries an
applied_at, or its rulings do.

Every path is relative to the store root (ruled 2026-08-31).
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from datetime import datetime, timezone

from . import store as store_module
from .store import (
    RULING_COLUMNS,
    SITTING_COLUMNS,
    Store,
    StoreError,
    id_sort_key,
    run_name,
    write_atomic,
)

# system/ on the path: the tool this command supersedes is still the record
# for the ruling map and for how a multi-line correction becomes siblings.
# Importing keeps ONE definition; a copy would drift, and the difference
# would land on Owner's records.
_SYSTEM = Path(__file__).resolve().parents[1]
if str(_SYSTEM) not in sys.path:
    sys.path.insert(0, str(_SYSTEM))

from apply_rulings import (  # noqa: E402  (after the path insert, on purpose)
    GRUND_REQUIRED,
    REPAIR,
    STATUS,
    normalise,
    split_lines,
)

RESPONSES = tuple(STATUS)
CHECKER = _SYSTEM / "check_integrity.py"


def squeeze(text: str) -> str:
    """The text with every whitespace character removed.

    Two strings that squeeze to the same thing differ only in whitespace —
    which is the only difference Owner has allowed a normaliser to make.
    """
    return re.sub(r"\s+", "", text or "")


# --- reading the sitting ----------------------------------------------------


def resolve_rulings(root: Path, given: str) -> Path:
    """The rulings file, however Owner names it.

    A path as given, a store-relative path, a bare file name in checks/, or
    just the sitting: apply batch_02 finds checks/rulings_batch_02.jsonl.
    """
    tries = [
        Path(given),
        root / given,
        root / "checks" / given,
        root / "checks" / f"{given}.jsonl",
        root / "checks" / f"rulings_{given}.jsonl",
    ]
    for path in tries:
        if path.is_file():
            return path
    raise StoreError(
        f"no rulings file for {given!r}. Sittings in this store: "
        + ", ".join(run_name(p) for p in store_module.rulings_files(root))
    )


def read_rulings(path: Path) -> tuple[list, list]:
    """(the rulings in file order, the refusals the file itself earns).

    File order is the order Owner made them, and the annotator refuses a second
    ruling on one id within one file (HTTP 409).  That guard is only a real
    duplicate check if nothing routes around it, so it is checked again here.
    """
    rows = store_module.read_jsonl(path)
    refusals, seen = [], {}
    rulings = []
    for position, row in enumerate(rows, 1):
        where = f"{path.name}:{position}"
        if not isinstance(row, dict):
            refusals.append(f"{where}: not a ruling object")
            continue
        rid, response = row.get("id"), row.get("response")
        if not isinstance(rid, str) or not rid:
            refusals.append(f"{where}: ruling without an id")
            continue
        if rid in seen:
            refusals.append(
                f"{rid}: two rulings in one file (lines {seen[rid]} and {position}) — "
                "one ruling per id, per sitting"
            )
            continue
        seen[rid] = position
        if response not in STATUS:
            refusals.append(
                f"{rid}: response {response!r} is outside the rubric "
                f"({', '.join(RESPONSES)})"
            )
            continue
        rulings.append(row)
    if not rows:
        refusals.append(f"{path.name}: no rulings in this file")
    return rulings, refusals


def pool_homes(root: Path) -> list:
    """The derived draw pools: inbox files under an underscore.

    inbox/_moral_pool.jsonl copies 199 records out of nine home inboxes, so
    a pooled id exists twice.  A verdict belongs on the home record; a pool
    is a frozen snapshot of a draw.
    """
    inbox = root / "inbox"
    if not inbox.is_dir():
        return []
    return sorted(p for p in inbox.glob("*.jsonl") if p.name.startswith("_"))


def locate(store: Store, root: Path, rulings: list) -> tuple[dict, list]:
    """(id -> the statement it judged, the refusals for the ones that miss).

    The lookup is `store.by_id` and nothing else, so it asks whichever backend
    the store keeps its records in.  The draw pools are read only to explain a
    miss — they are files beside the store, never a source of records — and a
    store whose pools are gone simply gets the shorter refusal.
    """
    located, refusals = {}, []
    pools = None
    for ruling in rulings:
        rid = ruling["id"]
        statement = store.by_id.get(rid)
        if statement is not None:
            if rid in store.duplicates:
                refusals.append(
                    f"{rid}: claimed by two home files "
                    f"({', '.join(store.duplicates[rid])}) — a verdict has one place to land"
                )
                continue
            located[rid] = statement
            continue
        if pools is None:
            pools = {}
            for path in pool_homes(root):
                for record in store_module.read_jsonl(path):
                    if isinstance(record, dict) and isinstance(record.get("id"), str):
                        pools.setdefault(record["id"], str(path.relative_to(root)))
        if rid in pools:
            refusals.append(
                f"{rid}: lives only in the derived draw pool {pools[rid]} — a verdict "
                "belongs on the home record, never on a snapshot of a draw"
            )
        else:
            refusals.append(f"{rid}: no record in any home file of this store")
    return located, refusals


# --- what one ruling does to one record -------------------------------------


def apply_to(record: dict, ruling: dict, run: str, accept_normalisation: bool = False):
    """(the record after the ruling, its siblings, what changed).

    Pure: it copies the record and returns the copy.  Nothing is written
    here, so the dry run and the write compute exactly the same thing.
    """
    rid = ruling["id"]
    response = ruling["response"]
    ts = ruling.get("ts")
    entry = {"run": run, "response": response, "ts": ts}
    after = copy.deepcopy(record)
    grund = (ruling.get("grund") or "").strip()
    change = {
        "id": rid,
        "response": response,
        "status_from": record.get("status"),
        "status_to": STATUS[response],
        "wording": None,
        "normalised": [],
        "siblings": [],
        "note": bool((ruling.get("note") or "").strip()),
        "grund": grund or None,
        "extra": [],
    }
    siblings = []

    # The reason, Owner's words, on any response and required on verwerfen: a
    # rejection that asserts no error is nothing but its reason .
    if response in GRUND_REQUIRED and not grund:
        raise StoreError(
            f"{rid}: {response} without a grund — a rejection that asserts no error "
            "is nothing but its reason. Give the ruling a \"grund\"."
        )
    if grund:
        after["grund"] = grund

    if response == "korrigieren":
        raw = ruling.get("corrected_text") or ""
        corrected, touched = normalise(raw)
        if not corrected.strip():
            raise StoreError(f"{rid}: korrigieren without corrected_text")
        if squeeze(corrected) != squeeze(raw) and not accept_normalisation:
            raise StoreError(
                f"{rid}: normalising Owner's correction would change more than whitespace "
                f"— refused. His standing permission covers whitespace and spelling; "
                f"show him the difference, or pass --accept-normalisation.\n"
                f"      as he wrote it: {raw[:120]!r}\n"
                f"      after          : {corrected[:120]!r}"
            )
        superseded = record.get("text") or ""
        parts = split_lines(corrected)
        if not isinstance(after.get("earlier_wordings"), list):
            after["earlier_wordings"] = []
        after["earlier_wordings"].append(
            {"text": superseded, "until_run": run, "ts": ts}
        )
        if not after.get("text_original"):
            after["text_original"] = superseded
        after["text"] = normalise(parts[0])[0]
        # The sentence as it stands is now Owner's (statement_author, the owner);
        # text_original and earlier_wordings keep whose it was.
        after["statement_author"] = store_module.owner_token()
        change["wording"] = {"from": superseded, "to": after["text"]}
        change["normalised"] = touched
        if len(parts) > 1:
            change["siblings"] = [f"{rid}{chr(97 + n)}" for n in range(1, len(parts))]
            change["extra"].append(
                f"Owner's correction came back as {len(parts)} lines: "
                f"{len(parts)} statements sharing this record's Belege"
            )

    if response in REPAIR:
        after["repair"] = REPAIR[response]
        change["extra"].append(f"repair {REPAIR[response]!r}")
    if response == "verwerfen":
        change["extra"].append("no repair — the rejection asserts no error")
    if response == "park":
        after["relevance"] = ruling.get("relevance_override") or "niedrig"
        change["extra"].append(f"relevance {after['relevance']!r}")
    if response == "skip":
        change["extra"].append("stays proposed, marked seen; returns with a wider context")

    after["status"] = STATUS[response]
    after["ruling"] = dict(entry)
    if not isinstance(after.get("rulings_applied"), list):
        after["rulings_applied"] = []
    after["rulings_applied"].append(dict(entry))
    if change["note"]:
        if not isinstance(after.get("mz_notes"), list):
            after["mz_notes"] = []
        after["mz_notes"].append(
            {"run": run, "ts": ts, "response": response, "note": ruling["note"]}
        )
    if response != "skip":
        after["status_note"] = f"Owner {(ts or '')[:10]}, {run}: {response}." + (
            " Notiz auf der Aussage (mz_notes)." if change["note"] else ""
        )

    if response == "korrigieren":
        parts = split_lines(normalise(ruling.get("corrected_text") or "")[0])
        for offset, part in enumerate(parts[1:], start=1):
            sibling = copy.deepcopy(after)
            sibling["id"] = f"{rid}{chr(97 + offset)}"
            sibling["text"] = normalise(part)[0]
            # Owner's own wording, out of Owner's own ruling: the siblings carry the
            # status and the ruling of the record they came from.  Leaving them
            # proposed would say an agent proposed them and Owner has not seen
            # them, and both halves are false.
            sibling["origin"] = (
                f"Split aus {rid}: Owner's Korrektur in {run} kam als {len(parts)} Zeilen "
                f"zurück. "
                f"Belege unverändert von {rid}."
            )
            siblings.append(sibling)

    return after, siblings, change


# --- writing ----------------------------------------------------------------


def rewrite(root: Path, home: str, touched: dict, siblings: list) -> None:
    """One home file, whole, with every untouched line kept byte for byte.

    Only the records a ruling reached are re-serialised.  A file the door
    rewrites must not come back differently punctuated in the thousand
    places nobody ruled on.
    """
    path = root / home
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            lines.append(line)
            continue
        record = json.loads(line)
        rid = record.get("id") if isinstance(record, dict) else None
        if isinstance(rid, str) and rid in touched:
            lines.append(json.dumps(touched[rid], ensure_ascii=False))
        else:
            lines.append(line)
    lines += [json.dumps(sibling, ensure_ascii=False) for sibling in siblings]
    write_atomic(path, "".join(line + "\n" for line in lines))


# --- writing the database (L6 phase two) ------------------------------------

# The record's status_note names where Owner's note went.  Over the files it went
# onto the record, in `mz_notes`; over the database it is the rulings row's own
# `note` column, and a note pointing at a field that is not there would send
# the next reader looking for it.
NOTE_HOME_FILES = "Notiz auf der Aussage (mz_notes)."
NOTE_HOME_DB = "Notiz in der Sitzung (rulings.note)."


def stamp(moment: datetime) -> str:
    """One moment as every timestamp in the store is written: ISO 8601, UTC, Z."""
    return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")


def sitting_kind(run_id: str) -> str:
    """batch_03 -> batch, calibration_01 -> calibration — the import's reading."""
    return run_id.rsplit("_", 1)[0] if "_" in run_id else run_id


def second_apply_refusals(root: Path, run_id: str, rulings: list) -> list[str]:
    """What the rulings table says about this sitting having been applied.

    L4: "No double or partial apply."  Over the database the evidence is in the
    table rather than on the records: a sitting whose row carries applied_at,
    or a ruling of it already stamped applied.  Both are checked, because the
    import stamps the rulings and the sitting from different places.
    """
    out = []
    rows = store_module.dolt_rows(
        root,
        "SELECT `name`, `applied_at` FROM `sittings` WHERE `name` = "
        + store_module.sql_literal(run_id),
        ("name", "applied_at"),
    )
    if rows and rows[0].get("applied_at"):
        out.append(
            f"{run_id}: the sittings table says this sitting was applied at "
            f"{rows[0]['applied_at']} — a rulings file is applied whole and exactly "
            "once (L4 rule 4)"
        )
    done = {
        row["statement_id"]
        for row in store_module.dolt_rows(
            root,
            "SELECT `statement_id` FROM `rulings` WHERE `sitting` = "
            + store_module.sql_literal(run_id)
            + " AND `applied_at` IS NOT NULL",
            ("statement_id",),
        )
    }
    for ruling in rulings:
        if ruling["id"] in done:
            out.append(
                f"{ruling['id']}: the rulings table already carries this sitting's "
                "verdict on it as applied — the same ruling cannot reach the record twice"
            )
    return out


def statement_update(statement, ruling: dict, after: dict) -> dict:
    """The columns one ruling changes on one statement row.

    Only what the rubric decides: nothing else on the row is touched, so a
    field nobody ruled on comes back exactly as it went in.
    """
    response = ruling["response"]
    values = {"status": after["status"]}
    if response == "korrigieren":
        values["text"] = after["text"]
        # text_original keeps the FIRST wording: a statement corrected twice
        # must not report its second-to-last sentence as its original.  Every
        # wording in between is in the store's history (L6).
        if not statement.record.get("text_original"):
            values["text_original"] = after["text_original"]
        # Owner's wording stands from here on (statement_author, the owner).
        values["statement_author"] = after["statement_author"]
    if response in REPAIR:
        values["repair"] = after["repair"]
    # The reason travels with any response and is required on verwerfen, where
    # no repair is named; an absent one leaves the column as it was.
    if after.get("grund"):
        values["grund"] = after["grund"]
    if response == "park":
        values["relevance"] = after["relevance"]
    if response != "skip" and after.get("status_note"):
        values["status_note"] = after["status_note"].replace(NOTE_HOME_FILES, NOTE_HOME_DB)
    return values


def dolt_plan(root: Path, run_id: str, rulings_file: str, applied: list, moment: datetime) -> dict:
    """Every row this apply would write, and the counts its commit names."""
    when = stamp(moment)
    ruling_rows, updates, statements, belege, links = [], [], [], [], []
    for item in applied:
        ruling, statement, after = item["ruling"], item["statement"], item["after"]
        ruling_rows.append(
            {
                "sitting": run_id,
                "position": item["position"],
                "statement_id": ruling["id"],
                "response": ruling["response"],
                "note": ruling.get("note"),
                "grund": after.get("grund"),
                "corrected_text": ruling.get("corrected_text"),
                "relevance_override": ruling.get("relevance_override"),
                "ts": ruling.get("ts"),
                "applied_at": when,
            }
        )
        updates.append(
            store_module.update_sql(
                "statements", statement_update(statement, ruling, after), {"id": ruling["id"]}
            )
        )
        # A multi-line correction is several statements sharing one record's
        # Belege .  The siblings are Owner's own wording out of
        # Owner's own ruling, so they enter by his hand and with the status the
        # ruling gave; the ruling row stays one per judged id.
        for sibling in item["siblings"]:
            statements.append(
                store_module.statement_row_from_record(
                    sibling, store_module.owner_token(), when,
                    statement.home or store_module.DOOR_HOME,
                )
            )
            for position, beleg in enumerate(statement.record.get("belege") or []):
                belege.append(
                    store_module.beleg_row_from_record(sibling["id"], position, beleg)
                )
            for term in statement.record.get("terms") or []:
                links.append({"statement_id": sibling["id"], "term_id": term})

    counts = Counter(item["ruling"]["response"] for item in applied)
    return {
        "rulings": ruling_rows,
        "updates": updates,
        "siblings": statements,
        "belege": belege,
        "statement_terms": links,
        "counts": counts,
        "sitting_row": {
            "name": run_id,
            "rulings_file": rulings_file,
            "task_file": None,
            "kind": sitting_kind(run_id),
            "served": None,
            "imported_at": None,
            "applied_at": when,
        },
    }


def dolt_script_for(plan: dict) -> str:
    """The whole SQL of one Apply, in the order the foreign keys need.

    Owner's rulings into the rulings table, his verdicts onto the records, any
    statement a correction split off, then the sitting closed with its
    applied_at.  It goes into one transaction and one commit (L6), so this
    builds a script and never runs one.
    """
    parts = []
    if plan["rulings"]:
        parts.append(
            store_module.upsert_sql(
                "rulings",
                RULING_COLUMNS,
                plan["rulings"],
                ("position", "response", "note", "grund", "corrected_text",
                 "relevance_override", "ts", "applied_at"),
            )
        )
    parts += plan["updates"]
    parts += store_module.statement_rows_sql(
        plan["siblings"], plan["belege"], plan["statement_terms"]
    )
    parts.append(
        store_module.upsert_sql(
            "sittings",
            SITTING_COLUMNS,
            [plan["sitting_row"]],
            ("rulings_file", "kind", "applied_at"),
        )
    )
    return "\n".join(parts)


def dolt_commit_message(run_id: str, plan: dict) -> str:
    """What this act is called in the history: the sitting and how it fell.

    L6: "every act of the door is one commit with the act as its message".
    The message is also what `notes --history` shows beside a wording, so it
    names the sitting a correction came out of.
    """
    order = [r for r in RESPONSES if plan["counts"].get(r)]
    counts = ", ".join(f"{response} {plan['counts'][response]}" for response in order)
    return (
        f"apply: sitting {run_id} · {len(plan['rulings'])} rulings · {counts or 'none'}"
    )


def write_dolt(root: Path, run_id: str, rulings_file: str, applied: list) -> dict:
    """The whole apply as one transaction and one commit (L6).

    "Apply is one transaction and one commit, so a partial apply cannot
    happen" — L6, Technology.  This is that sentence made true.
    """
    plan = dolt_plan(
        root, run_id, rulings_file, applied, datetime.now(timezone.utc)
    )
    # A correction that splits into siblings copies the parent's Belege, and
    # every Beleg row names the table Beleg's columns.  A database made before
    # they existed gets them here, as its own commit — the same migration
    # Ingest runs, and idempotent, so the second caller does nothing.
    if plan["belege"]:
        plan["schema_added"] = store_module.ensure_beleg_columns(root)
    # Every verdict is written as the whole row, which names statement_author
    # and grund; a database made before those columns existed gets them here,
    # each as its own commit.
    plan["statement_schema_added"] = store_module.ensure_statement_columns(root)
    # The rulings row carries the reason too, and `verwerfen` is a response the
    # table's check did not know before 2026-09-10.  Same migration shape,
    # before the write, and it touches no data.
    plan["ruling_schema_added"] = store_module.ensure_ruling_columns(root)
    plan["commit"] = store_module.dolt_act(
        root, dolt_script_for(plan), dolt_commit_message(run_id, plan)
    )
    return plan


def check_integrity(root: Path) -> tuple[str, int]:
    """The store's own checker, run over the store this command just wrote."""
    if not CHECKER.exists():
        return f"checker not found at {CHECKER}", 1
    done = subprocess.run(
        [sys.executable, str(CHECKER), str(root)],
        capture_output=True,
        text=True,
    )
    output = (done.stdout or "").strip().splitlines()
    last = output[-1] if output else (done.stderr or "").strip() or "checker said nothing"
    return last, done.returncode


# --- rendering --------------------------------------------------------------


def render(change: dict, home: str, note_home: str = NOTE_HOME_FILES) -> list:
    """One record's change as the dry run and the report show it.

    Status before and after, the wording a correction replaces and the one it
    puts there, anything a split makes, and where Owner's note went.
    """
    lines = [
        f"  {change['id']:<10} {change['response']:<12} "
        f"{change['status_from']} -> {change['status_to']:<10} {home}"
    ]
    if change["wording"]:
        same = " (unchanged — the record already carries this wording)" if (
            change["wording"]["from"] == change["wording"]["to"]
        ) else ""
        lines.append(f"      was : {change['wording']['from']}")
        lines.append(f"      now : {change['wording']['to']}{same}")
    for item in change["normalised"]:
        lines.append(f"      normalised: {item}")
    if change["siblings"]:
        lines.append(f"      splits into: {', '.join(change['siblings'])}")
    if change.get("grund"):
        lines.append(f"      grund: {change['grund']}")
    for item in change["extra"]:
        lines.append(f"      {item}")
    if change["note"]:
        lines.append(f"      note: 1, {note_home}")
    return lines


# --- the command ------------------------------------------------------------


def run(args) -> int:
    """Apply one sitting: read the rulings, collect every refusal, then write.

    The act Apply (L4), whole and exactly once — refusals are gathered over
    the whole file before anything is touched, and without --write this only
    shows what it would do.  Over the database the write is one transaction
    and one commit; over the phase-1 files it rewrites the home files.
    """
    root = Path(args.store)
    backend = store_module.choose_backend(root)
    path = resolve_rulings(root, args.rulings_file)
    run_id = run_name(path)
    accept = getattr(args, "accept_normalisation", False)

    store = store_module.load_store(root)
    rulings, refusals = read_rulings(path)
    located, missing = locate(store, root, rulings)
    refusals += missing
    if backend == "dolt":
        refusals += second_apply_refusals(root, run_id, rulings)

    changes, by_home, siblings_by_home = [], {}, {}
    applied = []
    legacy = []
    for position, ruling in enumerate(rulings, 1):
        rid = ruling["id"]
        statement = located.get(rid)
        if statement is None:
            continue
        stamped = statement.record.get("rulings_applied")
        if isinstance(stamped, list) and any(
            isinstance(e, dict) and e.get("run") == run_id for e in stamped
        ):
            refusals.append(
                f"{rid}: {run_id} is already applied to this record (rulings_applied) — "
                "a rulings file is applied whole and exactly once (L4 rule 4)"
            )
            continue
        old = statement.record.get("ruling")
        if isinstance(old, dict) and old.get("run") == run_id:
            legacy.append(rid)
        try:
            after, siblings, change = apply_to(statement.record, ruling, run_id, accept)
        except StoreError as error:
            refusals.append(str(error))
            continue
        changes.append((statement.home, change))
        by_home.setdefault(statement.home, {})[rid] = after
        if siblings:
            siblings_by_home.setdefault(statement.home, []).extend(siblings)
        applied.append(
            {
                "position": position,
                "ruling": ruling,
                "statement": statement,
                "after": after,
                "siblings": siblings,
            }
        )

    if legacy:
        refusals.append(
            f"{len(legacy)} record(s) already carry ruling.run == {run_id!r} from the "
            f"tool that predates rulings_applied ({', '.join(sorted(legacy, key=id_sort_key)[:6])}"
            f"{' …' if len(legacy) > 6 else ''}) — this sitting looks applied already. "
            "The door refuses rather than apply it twice; whether that field counts as "
            "evidence of a prior apply is Owner's to rule."
        )

    summary = {
        "run": run_id,
        "file": str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
        "rulings": len(rulings),
        "records": len(changes),
        "siblings": sum(len(v) for v in siblings_by_home.values()),
        "notes": sum(1 for _, change in changes if change["note"]),
        "refusals": refusals,
        "changes": [dict(change, home=home) for home, change in changes],
        "written": False,
        "integrity": None,
    }

    if getattr(args, "json", False) and refusals:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 1
    if not getattr(args, "json", False):
        print(f"apply {run_id} · {summary['file']} · {len(rulings)} rulings")
        note_home = NOTE_HOME_DB if backend == "dolt" else NOTE_HOME_FILES
        for home, change in sorted(changes, key=lambda row: id_sort_key(row[1]["id"])):
            for line in render(change, home, note_home):
                print(line)
        homes = sorted({home for home, _ in changes})
        print(
            f"\n{len(changes)} records in {len(homes)} home file"
            f"{'' if len(homes) == 1 else 's'} · {summary['siblings']} siblings · "
            f"{summary['notes']} notes onto their statements"
        )
    if refusals:
        print("\nREFUSED — nothing written:")
        for refusal in refusals:
            print(f"  {refusal}")
        return 1

    if not getattr(args, "write", False):
        summary["dry_run"] = True
        if getattr(args, "json", False):
            print(json.dumps(summary, ensure_ascii=False, indent=1))
        else:
            print("\nDRY RUN — nothing written. Re-run with --write to apply.")
        return 0

    if backend == "dolt":
        plan = write_dolt(root, run_id, summary["file"], applied)
        summary["written"] = True
        summary["commit"] = plan["commit"]
        # The phase-1 checker reads the JSON Lines files; over a store that has
        # moved they are a copy nobody looks at.  What holds this act together
        # is the one transaction and the schema's own constraints (L6).
        summary["integrity"] = "one transaction, one commit; the schema refused nothing"
        if getattr(args, "json", False):
            print(json.dumps(summary, ensure_ascii=False, indent=1))
        else:
            commit = plan["commit"]
            print(
                f"\nwritten to the store's tables · {len(plan['rulings'])} rulings, "
                f"{len(plan['updates'])} statements, {len(plan['siblings'])} siblings"
            )
            print(
                f"one commit: {(commit.get('commit_hash') or '?')[:12]} "
                f"{commit.get('message') or ''}"
            )
        return 0

    store_module.require_file_write_backend(root, "apply")
    for home, touched in by_home.items():
        rewrite(root, home, touched, siblings_by_home.get(home, []))
    summary["written"] = True
    last, code = check_integrity(root)
    summary["integrity"] = last
    if getattr(args, "json", False):
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(f"\nwritten to {len(by_home)} home file{'' if len(by_home) == 1 else 's'}")
        for home in sorted(by_home):
            print(f"  {home}")
        print(last)
    if code != 0 or not last.endswith("OK"):
        print(
            "the store is written and the checker is not clean — nothing is undone; "
            "read the checker's output before the next act.",
            file=sys.stderr,
        )
        return 1
    return 0


# --- wiring -----------------------------------------------------------------

HELP = "carry a sitting's rulings onto the records they judged (Apply, L4)"
DESCRIPTION = """\
Apply a sitting's rulings file, whole and exactly once.

ja -> attested; korrigieren -> corrected, Owner's wording replacing the
sentence and the superseded one kept; fehler_a and fehler_b -> rejected
with the repair named, sentence or Beleg; verwerfen -> rejected with no
repair, the ruling's grund saying why; park -> parked; skip -> stays
proposed, marked seen.  Owner's note goes onto the statement it was left on,
and a ruling's grund — free text — onto the statement and the rulings row.

Every refusal is collected before anything is written and refuses the whole
file: two rulings on one id, a response outside the rubric, a judged id
with no home record or one that lives only in a draw pool, korrigieren
without a corrected text, verwerfen without a grund, an id claimed by two
home files, and a run that is already applied.

The act: Apply (L4) — the only path by which a status other than proposed
enters the store, besides Owner's own entry.
The seam: "annotator to Aussagewerk" (L5), the sitting's rulings file.

Writes nothing without --write.
"""


def register(subparsers) -> None:
    """Add the apply command to the door's command line."""
    parser = subparsers.add_parser(
        "apply",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "rulings_file",
        help="the sitting's rulings file, or just the sitting (e.g. batch_02)",
    )
    parser.add_argument(
        "--write", action="store_true", help="apply it; without this nothing is touched"
    )
    parser.add_argument(
        "--accept-normalisation",
        action="store_true",
        help="allow a normalisation of Owner's correction that reaches beyond whitespace",
    )
    parser.add_argument("--json", action="store_true", help="the plan as JSON")
    parser.set_defaults(handler=run)
