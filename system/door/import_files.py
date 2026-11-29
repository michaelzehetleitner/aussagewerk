"""import-files — the phase-1 files move into the store's database.

Which act this realizes: a development act, not a ruling.  Nothing here
decides what a statement asserts; it moves records from JSON Lines files into
the Dolt database L6 puts the store in, and it changes no verdict on the way.
Every value Owner or a source wrote is carried byte for byte.

L6 Open 3, the order of building: "the door first, over the current files;
then the files move into the database behind the door, and the threads never
notice."  This is that second step.  The read backend is in store.py, so ask
and notes answer the same either way.

WHAT IS IMPORTED — Owner's selection, 2026-09-01, four rules:

  1. every statement whose status is not proposed
  2. every statement judged in any sitting under checks/ (skips included)
  3. every statement served in a sitting still in progress
  4. the unruled statements whose Belege are all Belegwerk receipts (doc_id,
     offsets and quote on every one of them), from the four home files Owner
     named: inbox_H9, inbox_H6, inbox_H5, inbox_HS

The count follows from the rules and is printed per rule and per home file;
`--ids-file` overrides the whole selection, so a different choice needs no
change here.  Everything not selected goes to the attic in three files, split
by what its Belege are made of, each record as it stands plus its home file.
The attic is outside the design (L6): nothing reads or writes it afterwards.

WHAT IS NOT DONE.  No phase-1 file is removed.  Removing them is a later,
separate step and Owner's to order: until he has read from the database and is
satisfied, the files are the store and the database is a copy.

DRY RUN BY DEFAULT.  Without --write nothing is created, and the whole plan
is printed: the selection, the attic split, every record that does not fit
the columns cleanly and where its odd fields would go, the merge proposals
whose targets are not in the selection, and the sittings.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path

from . import domains
from . import store as store_module
from .store import (
    BELEG_COLUMNS,
    BELEG_ELSEWHERE,
    BELEG_FIELDS,
    NEGATIVE_COLUMNS,
    RULING_COLUMNS,
    SITTING_COLUMNS,
    STATEMENT_COLUMNS,
    STATEMENT_ELSEWHERE,
    STATEMENT_FIELDS,
    STATEMENT_TERM_COLUMNS,
    TERM_COLUMNS,
    VERIFIED_FIELDS,
    Store,
    StoreError,
    id_sort_key,
    home_sort_key,
    insert_statements,
    values_sql,
    write_atomic,
)

# The insert helpers live in store.py now, next to the other half of the
# column maps: Ingest and Apply write rows too, and one definition cannot
# drift from itself.  Re-bound here because this module's callers know them
# under these names.
JSON_COLUMNS = store_module.JSON_COLUMNS
sql_json = store_module.sql_json
sql_literal = store_module.sql_literal

# Owner's four files, 2026-09-01.  Named, not derived: the rule is his choice of
# these four, and a rule that guessed them from the data would quietly widen
# the next time a file changed shape.
RECEIPT_HOMES = (
    "inbox/inbox_H9.jsonl",
    "inbox/inbox_H6.jsonl",
    "inbox/inbox_H5.jsonl",
    "inbox/inbox_HS.jsonl",
)

RULES = (
    ("decided", "status is not proposed"),
    ("judged", "ruled in a sitting, skips included"),
    ("in-progress", "served in a sitting still open"),
    ("receipts", "unruled, Belegwerk receipts only, in Owner's four files"),
)

# What makes a Beleg a Belegwerk receipt: its own locator, the span it names
# and the quote at that span.  Anything less resolves into a file, not into
# the Belegwerk (L3 statement 3; legacy file-store compatibility).
RECEIPT_KEYS = ("doc_id", "text_start", "text_end", "quote")

ATTIC = "attic/not_imported"
CATEGORY_FILE = {
    "belegwerk_receipts": "belegwerk_receipts.jsonl",
    "file_anchored": "file_anchored.jsonl",
    "no_beleg": "no_beleg.jsonl",
}

# The one entered_by value a phase-1 record can honestly carry: it came over
# in the extraction, whoever originally typed it.  Deciding per record which
# sentences are Owner's own would be reading authorship out of prose notes, and
# a guess in that column would say Owner entered something he did not.
ENTERED_BY = "extraction"

# The VARCHAR widths schema.sql declares, so the dry run can say "this value
# will not fit" before an INSERT says it.
WIDTHS = {
    "statements": {
        "id": 64, "text_lang": 8, "kind": 32, "composition": 16, "status": 16,
        "confidence": 16, "relevance": 16, "repair": 16, "merge_target_id": 255,
        "entered_by": 16, "entered_at": 40, "home_file": 255,
    },
    "belege": {
        "statement_id": 64, "doc_id": 64, "evidence_id": 64, "evidence_anchor": 255,
        "verified_ts": 40, "verified_trace": 64, "pdf_sha256": 64, "route": 16,
    },
    "rulings": {
        "sitting": 64, "statement_id": 64, "response": 16,
        "relevance_override": 16, "ts": 40, "applied_at": 40,
    },
    "sittings": {
        "name": 64, "rulings_file": 255, "task_file": 255, "kind": 32,
        "imported_at": 40, "applied_at": 40,
    },
    "terms": {"id": 64, "status": 16, "source_file": 255},
    "statement_terms": {"statement_id": 64, "term_id": 64},
    "negative_findings": {"id": 64, "kind": 64, "hits": 32, "statement_id": 64, "recorded_at": 40},
}


# --- what a Beleg is made of ------------------------------------------------


def is_receipt(beleg: dict) -> bool:
    """A Belegwerk receipt: doc_id, both offsets and the quote, all present."""
    return isinstance(beleg, dict) and all(beleg.get(key) is not None for key in RECEIPT_KEYS)


def belege_of(record: dict) -> list:
    """The record's Belege, skipping anything that is not one."""
    return [b for b in (record.get("belege") or []) if isinstance(b, dict)]


def category_of(record: dict) -> str:
    """Which of the three attic files a record belongs in.

    By material, not by ugliness: a record whose Belege ALL carry their own
    Belegwerk locator is a receipts record; one with any Beleg that resolves
    into a file instead is file-anchored; one with no Beleg at all is neither.
    """
    belege = belege_of(record)
    if not belege:
        return "no_beleg"
    if all(is_receipt(beleg) for beleg in belege):
        return "belegwerk_receipts"
    return "file_anchored"


# --- the sittings -----------------------------------------------------------


def task_file(root: Path, run: str) -> Path:
    """checks/task_<run>.jsonl — the set file a sitting was served as."""
    return Path(root) / "checks" / f"task_{run}.jsonl"


def served_ids(root: Path, run: str) -> list[str]:
    """The ids a sitting's task file put in front of Owner, in the served order."""
    path = task_file(root, run)
    if not path.is_file():
        return []
    return [
        record["id"]
        for record in store_module.read_jsonl(path)
        if isinstance(record, dict) and isinstance(record.get("id"), str)
    ]


def sittings_of(root: Path) -> list[dict]:
    """Every sitting under checks/, with its rulings and whether it is open.

    A sitting is still open when its task file served more records than its
    rulings file has rulings: Owner has not finished it, and what he has already
    served is in the selection so his next keystroke lands on a record the
    database holds.
    """
    root = Path(root)
    out = []
    for path in store_module.rulings_files(root):
        run = store_module.run_name(path)
        rulings = [r for r in store_module.read_jsonl(path) if isinstance(r, dict)]
        served = served_ids(root, run)
        out.append(
            {
                "name": run,
                "file": str(path.relative_to(root)),
                "task_file": (
                    str(task_file(root, run).relative_to(root))
                    if task_file(root, run).is_file()
                    else None
                ),
                "rulings": rulings,
                "served": served,
                "open": len(served) > len(rulings),
                "kind": run.rsplit("_", 1)[0] if "_" in run else run,
            }
        )
    return out


# --- the selection ----------------------------------------------------------


class Selection:
    """Which statements are imported, and by which rule each one got in."""

    def __init__(self, store: Store, root: Path, ids_file: Path | None = None):
        """Run Owner's four selection rules over the store, or read `ids_file` instead.

        The rules, in the order they claim a record: decided (a status other
        than proposed), judged in any sitting, served in a sitting still open,
        and unruled records whose Belege are all Belegwerk receipts in the four
        home files Owner named.  The first rule to claim a record keeps it, so
        `rule_of` says by which one each id got in.  An `ids_file` overrides
        the whole selection; ids in it that this store does not hold are kept
        as `unknown` and reported rather than passed over.
        """
        self.store = store
        self.root = Path(root)
        self.sittings = sittings_of(self.root)
        self.rule_of: dict = {}
        self.given: list = []
        self.unknown: list = []
        self.source = "the four rules"

        if ids_file is not None:
            self.source = f"--ids-file {ids_file}"
            for line in Path(ids_file).read_text(encoding="utf-8").splitlines():
                rid = line.strip()
                if not rid or rid.startswith("#"):
                    continue
                self.given.append(rid)
                if rid in store.by_id:
                    self.rule_of.setdefault(rid, "given")
                else:
                    self.unknown.append(rid)
        else:
            for statement in store.statements:
                if statement.status and statement.status != "proposed":
                    self.rule_of.setdefault(statement.id, "decided")
            for sitting in self.sittings:
                for ruling in sitting["rulings"]:
                    rid = ruling.get("id")
                    if isinstance(rid, str) and rid in store.by_id:
                        self.rule_of.setdefault(rid, "judged")
            for sitting in self.sittings:
                if not sitting["open"]:
                    continue
                for rid in sitting["served"]:
                    if rid in store.by_id:
                        self.rule_of.setdefault(rid, "in-progress")
            for statement in store.statements:
                if statement.home not in RECEIPT_HOMES or statement.id in self.rule_of:
                    continue
                belege = belege_of(statement.record)
                if belege and all(is_receipt(beleg) for beleg in belege):
                    self.rule_of[statement.id] = "receipts"

        self.ids = sorted(self.rule_of, key=id_sort_key)

    # -- what the rules caught

    def per_rule(self) -> Counter:
        """How many records each of Owner's four rules brought in."""
        return Counter(self.rule_of.values())

    def per_home(self, ids=None) -> Counter:
        """How the selected records spread over the home files they came from."""
        ids = self.ids if ids is None else ids
        return Counter(self.store.by_id[rid].home for rid in ids)

    def statements(self) -> list:
        """The selected records themselves, in id order."""
        return [self.store.by_id[rid] for rid in self.ids]

    def not_selected(self) -> list:
        """Everything the rules left out — what goes to the attic."""
        return [s for s in self.store.statements if s.id not in self.rule_of]

    def attic(self) -> dict:
        """The left-out records split by what their Belege are made of.

        By material, not by ugliness: all receipts, any file-anchored Beleg, or
        no Beleg at all.  The attic is outside the design (L6) — nothing reads
        it afterwards — so the split has to be legible without the store.
        """
        out: dict = {name: [] for name in CATEGORY_FILE}
        for statement in self.not_selected():
            out[category_of(statement.record)].append(statement)
        return out

    def merge_targets_missing(self) -> list:
        """Merge proposals inside the selection whose target is not in it.

        Reported, and the target id is stored anyway: a proposal is a record of
        what an agent proposed, and dropping half of it because the other half
        did not come along would rewrite the proposal (L3 statement 4).
        """
        out = []
        for statement in self.statements():
            merge = statement.record.get("merge_candidate")
            if not isinstance(merge, dict):
                continue
            target = merge.get("target_id")
            if isinstance(target, str) and target not in self.rule_of:
                out.append(
                    {
                        "id": statement.id,
                        "target_id": target,
                        "in_store": target in self.store.by_id,
                        "home": self.store.by_id[target].home
                        if target in self.store.by_id
                        else merge.get("target_file"),
                    }
                )
        return out


# --- terms, rulings and negative findings ------------------------------------


def all_terms(root: Path) -> list[dict]:
    """The index and the staged terms, each with the file it came out of.

    terms.jsonl is the index (label / label_alt); the A-harvest staged its own
    inside the inbox (label_de / label_alt_de).  Both are terms and both are
    imported: the inbox_A statements point at the staged ones, and a term
    reference that resolves to nothing cannot help anyone find a statement.
    """
    root = Path(root)
    out, seen = [], set()

    def take(record: dict, home: str) -> None:
        """Keep this term under its id, unless that id is already taken.

        First file wins, and terms.jsonl is read first: the index is the
        authority, the staged inbox terms only fill the gaps it leaves.
        """
        tid = record.get("id")
        if not isinstance(tid, str) or tid in seen:
            return
        seen.add(tid)
        out.append({"record": record, "home": home})

    index = root / "terms.jsonl"
    if index.exists():
        for record in store_module.read_jsonl_lenient(index):
            if isinstance(record, dict):
                take(record, "terms.jsonl")
    for path in store_module.candidate_home_files(root):
        for record in store_module.read_jsonl_lenient(path):
            if store_module.is_term_record(record):
                take(record, str(path.relative_to(root)))
    return out


def applied_at_of(store: Store, sitting: str) -> dict:
    """statement id -> when this sitting's verdict reached the record.

    The tool that predates the door wrote `ruling: {run, response, ts}` onto
    every record it touched.  That stamp is the only record there is of an
    apply having happened, so it is what applied_at is taken from; a sitting
    nothing carries is one that has not been applied.

    The sitting's own applied_at is the latest of the stamps that came along
    with the import, so it says when the rulings THIS TABLE HOLDS were
    applied.  Under the four rules that is every judged record; under an
    --ids-file override it is what the override kept.
    """
    out = {}
    for statement in store.statements:
        ruling = statement.record.get("ruling")
        if isinstance(ruling, dict) and ruling.get("run") == sitting and ruling.get("ts"):
            out[statement.id] = ruling["ts"]
    return out


def negative_findings(root: Path) -> list[dict]:
    """The findings with an id each: their own where they have one, N-<n> else.

    Two record shapes in one file (L6 debt).  Nothing is normalised away:
    `raw` keeps whichever shape the record had, whole, and the columns beside
    it are the fields a query needs to find it again.
    """
    out = []
    number = 0
    for record in store_module.load_negative_findings(root):
        raw = {key: value for key, value in record.items() if key != "_home"}
        given = raw.get("finding_id")
        if isinstance(given, str) and given.strip():
            rid = given
        else:
            number += 1
            rid = f"N-{number}"
        out.append(
            {
                "id": rid,
                "assigned": not (isinstance(given, str) and given.strip()),
                "kind": raw.get("type") or raw.get("record_type"),
                "claim": raw.get("claim_negated") or raw.get("befund"),
                "query": raw.get("query"),
                "scope": raw.get("scope"),
                "hits": None if raw.get("hits") is None else str(raw.get("hits")),
                "recorded_at": None,
                "raw": raw,
            }
        )
    return out


# --- the rows ---------------------------------------------------------------


def statement_row(statement, home: str) -> dict:
    """One record as a row of `statements`, plus everything left over."""
    record = statement.record
    row = {column: None for column in STATEMENT_COLUMNS}
    row["id"] = statement.id
    for column, name in STATEMENT_FIELDS.items():
        row[column] = record.get(name)
    merge = record.get("merge_candidate")
    legacy = {
        key: value for key, value in record.items() if key not in STATEMENT_ELSEWHERE
    }
    if isinstance(merge, dict):
        row["merge_target_id"] = merge.get("target_id")
        row["merge_target_text"] = merge.get("target_text")
        rest = {k: v for k, v in merge.items() if k not in ("target_id", "target_text")}
        if rest:
            legacy["merge_candidate"] = rest
    elif merge is not None:
        legacy["merge_candidate"] = merge
    row["entered_by"] = ENTERED_BY
    row["entered_at"] = None
    row["home_file"] = home
    row["legacy_json"] = legacy or None
    return row


def beleg_row(statement_id: str, position: int, beleg: dict) -> dict:
    """One Beleg as a row of `belege`, nothing of it left behind.

    The columns the map names, the verification block spread over its four,
    and every remaining field into legacy_json — the holding pen for what has
    no column, so the import carries the record whole.
    """
    row = {column: None for column in BELEG_COLUMNS}
    row["statement_id"] = statement_id
    row["position"] = position
    for column, name in BELEG_FIELDS.items():
        row[column] = beleg.get(name)
    verified = beleg.get("verified")
    legacy = {key: value for key, value in beleg.items() if key not in BELEG_ELSEWHERE}
    if isinstance(verified, dict):
        for column, name in VERIFIED_FIELDS.items():
            row[column] = verified.get(name)
        rest = {k: v for k, v in verified.items() if k not in VERIFIED_FIELDS.values()}
        if rest:
            legacy["verified"] = rest
    elif verified is not None:
        legacy["verified"] = verified
    row["legacy_json"] = legacy or None
    return row


def term_row(entry: dict) -> dict:
    """One term as a row of `terms`, whichever label shape it came in.

    The index writes label / label_alt, the A-harvest staged label_de /
    label_alt_de; both are terms.  `status` stays NULL: L6 records the debt
    that the term index has no status field yet, and the import invents none.
    """
    record, home = entry["record"], entry["home"]
    row = {column: None for column in TERM_COLUMNS}
    row["id"] = record.get("id")
    row["label"] = record.get("label") or record.get("label_de")
    row["label_alt"] = record.get("label_alt") or record.get("label_alt_de")
    row["definition_beleg"] = record.get("definition_beleg")
    row["status"] = None  # L6 debt: the term index has no status field yet
    row["source_file"] = home
    legacy = {
        key: value
        for key, value in record.items()
        if key
        not in ("id", "label", "label_de", "label_alt", "label_alt_de", "definition_beleg")
    }
    row["legacy_json"] = legacy or None
    return row


def too_long(table: str, rows: list, columns) -> list[str]:
    """Values that would not fit their VARCHAR — caught before the INSERT."""
    out = []
    widths = WIDTHS.get(table, {})
    for row in rows:
        for column in columns:
            width = widths.get(column)
            value = row.get(column)
            if width and isinstance(value, str) and len(value) > width:
                out.append(
                    f"{table}.{column} on {row.get('id') or row.get('statement_id')}: "
                    f"{len(value)} characters, the column holds {width}"
                )
    return out


# --- the whole plan ---------------------------------------------------------


def build_plan(root: Path, store: Store, selection: Selection) -> dict:
    """Every row that would be written, and everything worth saying about it."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    statements, belege, links = [], [], []
    for statement in selection.statements():
        statements.append(statement_row(statement, statement.home))
        for position, beleg in enumerate(belege_of(statement.record)):
            belege.append(beleg_row(statement.id, position, beleg))
        for term in statement.record.get("terms") or []:
            if isinstance(term, str):
                links.append({"statement_id": statement.id, "term_id": term})

    terms = [term_row(entry) for entry in all_terms(root)]
    findings = negative_findings(root)

    rulings, sittings, dropped = [], [], []
    for sitting in selection.sittings:
        applied = applied_at_of(store, sitting["name"])
        stamps = []
        for position, ruling in enumerate(sitting["rulings"], 1):
            rid = ruling.get("id")
            if rid not in selection.rule_of:
                dropped.append({"sitting": sitting["name"], "id": rid})
                continue
            when = None if sitting["open"] else applied.get(rid)
            if when:
                stamps.append(when)
            rulings.append(
                {
                    "sitting": sitting["name"],
                    "position": position,
                    "statement_id": rid,
                    "response": ruling.get("response"),
                    "note": ruling.get("note"),
                    # The reason a ruling gives ; absent from
                    # every phase-1 file, carried anyway so nothing is dropped.
                    "grund": ruling.get("grund"),
                    "corrected_text": ruling.get("corrected_text"),
                    "relevance_override": ruling.get("relevance_override"),
                    "ts": ruling.get("ts"),
                    "applied_at": when,
                }
            )
        sittings.append(
            {
                "name": sitting["name"],
                "rulings_file": sitting["file"],
                "task_file": sitting["task_file"],
                "kind": sitting["kind"],
                "served": len(sitting["served"]) or None,
                "imported_at": now,
                "applied_at": max(stamps) if stamps else None,
                "_open": sitting["open"],
                "_rulings": len(sitting["rulings"]),
                "_served": len(sitting["served"]),
            }
        )

    known_terms = {row["id"] for row in terms}
    plan = {
        "root": str(root),
        "now": now,
        "statements": statements,
        "belege": belege,
        "statement_terms": links,
        "terms": terms,
        "rulings": rulings,
        "sittings": sittings,
        "negative_findings": findings,
        "dropped_rulings": dropped,
        "unresolved_terms": sorted(
            {link["term_id"] for link in links if link["term_id"] not in known_terms}
        ),
        "attic": selection.attic(),
        "merge_missing": selection.merge_targets_missing(),
    }
    plan["overlong"] = (
        too_long("statements", statements, STATEMENT_COLUMNS)
        + too_long("belege", belege, BELEG_COLUMNS)
        + too_long("rulings", rulings, RULING_COLUMNS)
        + too_long("terms", terms, TERM_COLUMNS)
        + too_long("statement_terms", links, STATEMENT_TERM_COLUMNS)
        + too_long("negative_findings", findings, NEGATIVE_COLUMNS)
    )
    return plan


def legacy_report(plan: dict) -> dict:
    """Which fields had no column, on how many records, with a few examples."""
    out: dict = {"statements": {}, "belege": {}, "terms": {}}
    for row in plan["statements"]:
        for key in (row.get("legacy_json") or {}):
            entry = out["statements"].setdefault(key, {"count": 0, "ids": []})
            entry["count"] += 1
            if len(entry["ids"]) < 6:
                entry["ids"].append(row["id"])
    for row in plan["belege"]:
        for key in (row.get("legacy_json") or {}):
            entry = out["belege"].setdefault(key, {"count": 0, "ids": []})
            entry["count"] += 1
            if len(entry["ids"]) < 6:
                entry["ids"].append(f"{row['statement_id']}[{row['position']}]")
    for row in plan["terms"]:
        for key in (row.get("legacy_json") or {}):
            entry = out["terms"].setdefault(key, {"count": 0, "ids": []})
            entry["count"] += 1
            if len(entry["ids"]) < 6:
                entry["ids"].append(row["id"])
    return out


# --- the writing ------------------------------------------------------------


def schema_sql(domain: str = domains.RESEARCH, tokens=None) -> str:
    """door/schema.sql — the tables, read from the file that defines them.

    L6: the schema is the authority for shape and every schema change is a
    commit, so it lives in one file rather than in strings here.  The file
    writes `owner` where the owner token stands; a new store's
    checks name its own owner's token, the profile's person.owner_token
    (Contract F, F.8 point 1).  A domain variant other than research narrows
    the kind and link checks to its template's vocabularies (door/domains.py);
    research is the file as it stands.  `tokens`, a store's persons
    (door/persons.py), puts every one of them where the owner token stands;
    without them the owner token alone, as before.
    """
    tokens = list(tokens) if tokens else [store_module.owner_token()]
    text = (Path(__file__).resolve().parent / "schema.sql").read_text(encoding="utf-8")
    text = text.replace("'owner+llm'", ", ".join(f"'{token}+llm'" for token in tokens))
    text = text.replace("'owner'", ", ".join(f"'{token}'" for token in tokens))
    if domains.variant(domain) != domains.RESEARCH:
        text = domains.narrow(text, domains.template(domain))
    return text


def import_script(plan: dict) -> str:
    """The whole import as one transaction.

    Dolt autocommits statement by statement, so a script that failed halfway
    would leave half an import behind.  Inside one transaction an error takes
    the whole thing with it and the database stays empty — the same rule as
    Apply's: no partial write (L4).
    """
    parts = ["START TRANSACTION;"]
    parts += insert_statements("statements", STATEMENT_COLUMNS, plan["statements"])
    parts += insert_statements("belege", BELEG_COLUMNS, plan["belege"])
    parts += insert_statements("terms", TERM_COLUMNS, plan["terms"])
    parts += insert_statements("statement_terms", STATEMENT_TERM_COLUMNS, plan["statement_terms"])
    parts += insert_statements("sittings", SITTING_COLUMNS, plan["sittings"])
    parts += insert_statements("rulings", RULING_COLUMNS, plan["rulings"])
    parts += insert_statements("negative_findings", NEGATIVE_COLUMNS, plan["negative_findings"])
    parts.append("COMMIT;")
    return "\n".join(parts) + "\n"


def attic_text(statements: list) -> str:
    """The records as they stand, each with the home file it came out of."""
    rows = []
    for statement in statements:
        record = dict(statement.record)
        record["home_file"] = statement.home
        rows.append(record)
    return store_module.dump_jsonl(rows)


def commit_message(plan: dict) -> str:
    """What the import is called in the history: everything it carried across.

    This is the first commit every imported record's history begins at, so
    `notes --history` shows it under the wording a statement arrived with.
    """
    return (
        "import: phase-1 files → store: "
        f"{len(plan['statements'])} statements, {len(plan['belege'])} Belege, "
        f"{len(plan['terms'])} terms, {len(plan['statement_terms'])} term links, "
        f"{len(plan['rulings'])} rulings in {len(plan['sittings'])} sittings, "
        f"{len(plan['negative_findings'])} negative findings"
    )


def write_database(root: Path, plan: dict) -> dict:
    """Create the database, apply the schema, import, commit.  Timed."""
    where = store_module.database_dir(root)
    if where.exists():
        raise StoreError(
            f"{where} exists already — import-files creates the database and never "
            "writes into one that is there. Move it aside, or import into a copy."
        )
    timings = {}
    # The profile's values first: without them nothing is made at all.
    email, schema = store_module.dolt_email(), schema_sql()
    where.mkdir(parents=True)
    start = time.perf_counter()
    try:
        store_module.dolt(root, ["init", "--name", store_module.DOLT_NAME, "--email", email])
    except StoreError:
        # The directory was made one line ago and dolt put nothing in it, so
        # taking it away again leaves the store exactly as it was.  rmdir and
        # not rmtree: if anything IS in there, it stays and is reported.
        with suppress(OSError):
            where.rmdir()
        raise
    timings["init"] = time.perf_counter() - start

    start = time.perf_counter()
    store_module.dolt_script(root, schema)
    timings["schema"] = time.perf_counter() - start

    script = import_script(plan)
    timings["script_bytes"] = len(script.encode("utf-8"))
    timings["script_statements"] = script.count(";\n")
    start = time.perf_counter()
    store_module.dolt_script(root, script)
    timings["import"] = time.perf_counter() - start

    start = time.perf_counter()
    for name, statements in plan["attic"].items():
        write_atomic(Path(root) / ATTIC / CATEGORY_FILE[name], attic_text(statements))
    timings["attic"] = time.perf_counter() - start

    start = time.perf_counter()
    store_module.dolt(root, ["add", "-A"])
    store_module.dolt(root, ["commit", "-m", commit_message(plan)])
    timings["commit"] = time.perf_counter() - start

    # The import is the store's first commit, so it is the first thing the
    # backup carries.  It does not go through `dolt_act` — the import script
    # brings its own transaction — so the backup is called here by name.
    start = time.perf_counter()
    store_module.after_act(root, commit_message(plan))
    timings["backup"] = time.perf_counter() - start
    return timings


# --- verification -----------------------------------------------------------


def verify(root: Path, selection: Selection) -> tuple[bool, list[str]]:
    """Read both backends and compare what each says about the same store."""
    lines = []
    files = selection.store
    kept = {rid: files.by_id[rid] for rid in selection.ids}
    database = store_module.load_store(root, backend="dolt")

    ok = True

    def show(value) -> str:
        """One compared value as a line of the verify report."""
        if isinstance(value, dict):
            return " · ".join(f"{k} {v}" for k, v in sorted(value.items())) or "nothing"
        return str(value)

    def check(name: str, left, right) -> None:
        """Compare one thing on both sides; a difference makes the verify fail."""
        nonlocal ok
        if left == right:
            lines.append(f"  ok   {name}: {show(left)}")
        else:
            ok = False
            lines.append(f"  DIFF {name}: files [{show(left)}] · database [{show(right)}]")

    check("statement count", len(kept), len(database.by_id))
    check(
        "per status",
        dict(Counter(s.status for s in kept.values())),
        dict(Counter(s.status for s in database.statements)),
    )
    only_files = sorted(set(kept) - set(database.by_id), key=id_sort_key)
    only_db = sorted(set(database.by_id) - set(kept), key=id_sort_key)
    if only_files or only_db:
        ok = False
        lines.append(f"  DIFF ids: only in the files {only_files[:10]}, only in the database {only_db[:10]}")
    else:
        lines.append(f"  ok   ids: the same {len(kept)}")

    text_diff, beleg_diff, field_diff, quote_diff, term_diff = [], [], [], [], []
    for rid, statement in kept.items():
        other = database.by_id.get(rid)
        if other is None:
            continue
        if statement.text != other.text:
            text_diff.append(rid)
        mine, theirs = belege_of(statement.record), belege_of(other.record)
        if len(mine) != len(theirs):
            beleg_diff.append(rid)
        else:
            for position, (one, two) in enumerate(zip(mine, theirs)):
                for key in ("quote", "doc_id", "text_start", "text_end", "printed_pages", "work"):
                    if one.get(key) != two.get(key):
                        quote_diff.append(f"{rid}[{position}].{key}")
        # The term links are a set (L6: derived from the statements), so they
        # are compared as one; their order in the record is not a fact.
        if sorted(statement.terms) != sorted(other.terms):
            term_diff.append(rid)
        for field in ("status", "kind", "origin", "status_note", "note", "frage"):
            if statement.record.get(field) != other.record.get(field):
                field_diff.append(f"{rid}.{field}")
    for name, found in (
        ("texts byte for byte", text_diff),
        ("Beleg counts", beleg_diff),
        ("Beleg quotes, doc ids, offsets, pages", quote_diff),
        ("term links, as sets", term_diff),
        ("status/kind/origin/notes", field_diff),
    ):
        if found:
            ok = False
            lines.append(f"  DIFF {name}: {len(found)} differ, e.g. {found[:6]}")
        else:
            lines.append(f"  ok   {name}: {len(kept)} statements agree")

    file_rulings = Counter(
        r["_run"] for r in store_module.load_rulings_files(root) if r.get("id") in selection.rule_of
    )
    db_rulings = Counter(r["_run"] for r in store_module.load_rulings_dolt(root))
    check("rulings per sitting", dict(file_rulings), dict(db_rulings))
    return ok, lines


# --- rendering --------------------------------------------------------------


def render_plan(root: Path, selection: Selection, plan: dict) -> list[str]:
    """What the import would carry, by rule and by home file, and what it leaves.

    The dry run's text, and the same text after the act: the counts follow
    from Owner's four rules, so they are shown per rule rather than as one total.
    """
    lines = []
    counts = selection.per_rule()
    lines.append(f"import-files · store {root} · selection by {selection.source}")
    lines.append("")
    lines.append("the selection")
    if selection.source == "the four rules":
        totals = {
            "judged": sum(len(s["rulings"]) for s in selection.sittings),
            "in-progress": sum(len(s["served"]) for s in selection.sittings if s["open"]),
        }
        for number, (rule, what) in enumerate(RULES, 1):
            extra = ""
            if rule in totals:
                extra = f"   ({totals[rule]} in the sittings, the rest already caught above)"
            lines.append(f"  rule {number} · {rule:<12} {counts.get(rule, 0):>4} new  · {what}{extra}")
    else:
        lines.append(f"  given          {counts.get('given', 0):>4}")
        if selection.unknown:
            lines.append(
                f"  NOT IN THE STORE {len(selection.unknown)}: {', '.join(selection.unknown[:8])}"
            )
    lines.append(f"  {'-' * 60}")
    lines.append(f"  {len(selection.ids)} statements · {len(plan['belege'])} Belege · "
                 f"{len(plan['statement_terms'])} term links")
    lines.append("")
    lines.append("per home file")
    for home, count in sorted(selection.per_home().items(), key=lambda kv: home_sort_key(kv[0])):
        lines.append(f"  {home:<38} {count:>4}")

    lines.append("")
    lines.append(f"the attic — {ATTIC}/ · what is not imported, each record as it stands "
                 f"plus its home file")
    for name, statements in plan["attic"].items():
        per_home = Counter(s.home for s in statements)
        lines.append(f"  {CATEGORY_FILE[name]:<28} {len(statements):>5} records")
        for home, count in sorted(per_home.items(), key=lambda kv: home_sort_key(kv[0])):
            lines.append(f"      {home:<36} {count:>5}")
    lines.append(f"  {'-' * 60}")
    lines.append(f"  {sum(len(v) for v in plan['attic'].values())} records to the attic; "
                 f"no phase-1 file is removed")

    lines.append("")
    lines.append("the sittings")
    for row in plan["sittings"]:
        state = (
            "OPEN — applied_at NULL"
            if row["_open"]
            else f"applied_at {row['applied_at'] or 'NULL — nothing carries this sitting'}"
        )
        lines.append(
            f"  {row['name']:<16} {row['_rulings']:>3} rulings of {row['_served']:>3} served"
            f" · kind {row['kind']} · {state}"
        )
    imported = Counter(r["sitting"] for r in plan["rulings"])
    lines.append(f"  {sum(imported.values())} rulings imported: "
                 + ", ".join(f"{k} {v}" for k, v in sorted(imported.items())))
    if plan["dropped_rulings"]:
        lines.append(
            f"  {len(plan['dropped_rulings'])} ruling(s) NOT imported — their statement is "
            "not in the selection:"
        )
        for row in plan["dropped_rulings"][:12]:
            lines.append(f"      {row['sitting']} · {row['id']}")

    lines.append("")
    lines.append("what does not fit the columns cleanly")
    report = legacy_report(plan)
    for table in ("statements", "belege", "terms"):
        entries = report[table]
        if not entries:
            lines.append(f"  {table}: every field has a column")
            continue
        lines.append(f"  {table} → legacy_json (kept verbatim, nothing dropped):")
        for key, entry in sorted(entries.items(), key=lambda kv: -kv[1]["count"]):
            lines.append(
                f"      {key:<28} {entry['count']:>4} · e.g. {', '.join(entry['ids'])}"
            )
    assigned = [row for row in plan["negative_findings"] if row["assigned"]]
    lines.append(
        f"  negative_findings: {len(assigned)} of {len(plan['negative_findings'])} carry no id "
        f"of their own and are given N-1 … N-{len(assigned)} in file order; "
        f"{len(plan['negative_findings']) - len(assigned)} bring their own "
        f"({', '.join(r['id'] for r in plan['negative_findings'] if not r['assigned']) or 'none'})."
        " The whole record is kept in `raw`."
    )
    staged = [row for row in plan["terms"] if row["source_file"] != "terms.jsonl"]
    lines.append(
        f"  terms: {len(plan['terms'])} imported — {len(plan['terms']) - len(staged)} from "
        f"terms.jsonl, {len(staged)} staged in the inbox (label_de/label_alt_de, read into "
        "label/label_alt); status NULL for all of them, the index has none yet (L6 debt)."
    )
    lines.append(
        "  statements: entered_by is 'extraction' for every record — they came over in the "
        "2026-08-31 extraction, whoever typed them; entered_at is NULL, no record carries one. "
        "The finer provenance stays in `origin`, verbatim."
    )
    if plan["unresolved_terms"]:
        lines.append(
            f"  {len(plan['unresolved_terms'])} term reference(s) resolve to no term: "
            + ", ".join(plan["unresolved_terms"][:8])
        )
    if plan["overlong"]:
        lines.append("  VALUES THAT WOULD NOT FIT THEIR COLUMN — the import would be refused:")
        for item in plan["overlong"][:12]:
            lines.append(f"      {item}")

    lines.append("")
    lines.append("merge proposals whose target is not in the selection")
    if not plan["merge_missing"]:
        lines.append("  none — every proposed merge target is imported with its proposal")
    else:
        for row in plan["merge_missing"]:
            where = row["home"] or "nowhere in this store"
            lines.append(
                f"  {row['id']} → {row['target_id']} · "
                f"{'in the store, not selected: ' + str(where) if row['in_store'] else 'not a record of this store: ' + str(where)}"
                " · the target id is stored anyway"
            )
    return lines


# --- the command ------------------------------------------------------------


def run(args) -> int:
    """Move the phase-1 files into the database (L6 Open 3, the second step).

    A development act, not a ruling: it changes no verdict and every value Owner
    or a source wrote is carried byte for byte.  The files are read
    explicitly, never through whichever backend the store now has.  Dry run by
    default; --write creates the database, applies the schema and commits the
    import as one transaction; --verify reads both sides and compares them.
    """
    root = Path(args.store)
    store = store_module.load_store(root, backend="files")
    store.require_unique_ids()

    ids_file = Path(args.ids_file) if getattr(args, "ids_file", None) else None
    if ids_file is not None and not ids_file.is_file():
        raise StoreError(f"no ids file at {ids_file}")
    selection = Selection(store, root, ids_file)
    plan = build_plan(root, store, selection)

    summary = {
        "store": str(root),
        "selection": selection.source,
        "per_rule": dict(selection.per_rule()),
        "per_home": dict(selection.per_home()),
        "statements": len(plan["statements"]),
        "belege": len(plan["belege"]),
        "statement_terms": len(plan["statement_terms"]),
        "terms": len(plan["terms"]),
        "rulings": len(plan["rulings"]),
        "sittings": [
            {k: v for k, v in row.items() if not k.startswith("_")} for row in plan["sittings"]
        ],
        "negative_findings": len(plan["negative_findings"]),
        "dropped_rulings": plan["dropped_rulings"],
        "attic": {
            CATEGORY_FILE[name]: len(rows) for name, rows in plan["attic"].items()
        },
        "merge_targets_missing": plan["merge_missing"],
        "legacy_fields": legacy_report(plan),
        "unknown_ids": selection.unknown,
        "overlong": plan["overlong"],
        "written": False,
        "verified": None,
    }

    if not args.json:
        for line in render_plan(root, selection, plan):
            print(line)

    if selection.unknown:
        raise StoreError(
            f"{len(selection.unknown)} id(s) in {ids_file} are in no home file of this store: "
            + ", ".join(selection.unknown[:8])
        )
    if plan["overlong"]:
        raise StoreError(
            "values that would not fit their column; the schema has to grow before this import"
        )

    if args.write:
        timings = write_database(root, plan)
        summary["written"] = True
        summary["timings"] = timings
        if not args.json:
            print("")
            print(f"written · {store_module.database_dir(root)}")
            print(
                f"  init {timings['init']:.2f}s · schema {timings['schema']:.2f}s · "
                f"import {timings['import']:.2f}s "
                f"({timings['script_statements']} SQL statements, "
                f"{timings['script_bytes'] / 1024:.0f} KiB) · attic {timings['attic']:.2f}s · "
                f"commit {timings['commit']:.2f}s · backup {timings['backup']:.2f}s"
            )
            print(f"  {commit_message(plan)}")
            print("  the phase-1 files are untouched; removing them is a later, separate step")
    elif not args.verify:
        if not args.json:
            print("")
            print("DRY RUN — nothing created. Re-run with --write to build the database.")
        summary["dry_run"] = True

    if args.verify:
        ok, lines = verify(root, selection)
        summary["verified"] = ok
        summary["verify"] = lines
        if not args.json:
            print("")
            print("verify · the same store read through both backends")
            for line in lines:
                print(line)
            print("  " + ("both backends agree" if ok else "THE BACKENDS DISAGREE"))
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0 if ok else 1

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


HELP = "move the phase-1 files into the store's database (L6 phase two)"
DESCRIPTION = """\
Import the phase-1 JSON Lines files into the Dolt database L6 puts the store
in, and put everything not imported in the attic.

The selection, Owner's, 2026-09-01: every statement whose status is not
proposed; every statement judged in any sitting, skips included; every
statement served in a sitting still in progress; and the unruled statements
whose Belege are all Belegwerk receipts, from inbox_H9, inbox_H6, inbox_H5
and inbox_HS.  --ids-file overrides all four.

The act: a development act, not a ruling.  No verdict changes on the way and
every value is carried byte for byte.
The seam: none.  This is the store moving house behind the door (L6 Open 3).

Writes nothing without --write, refuses a database that is already there, and
removes no phase-1 file.
"""


def register(subparsers) -> None:
    """Add the import-files command to the door's command line."""
    parser = subparsers.add_parser(
        "import-files",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--ids-file",
        help="one statement id per line; overrides the whole selection",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="create the database and import; without this nothing is created",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="read the store through both backends and compare; exit 1 on a difference",
    )
    parser.add_argument("--json", action="store_true", help="the plan as JSON")
    parser.set_defaults(handler=run)
