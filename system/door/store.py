"""Shared store access for the door.

Which act this realizes: none.  Reading the store is not an act (L4).  It
serves the last seam in L5's table, "Aussagewerk to Owner, to research threads":
the discussable set with its Belege and printed pages, the notes on it, the
negative findings.  Every command above this module (ask, notes) works on
loaded records and never opens a store file itself.

L6 puts the store in a versioned database with JSON Lines at the seams; phase
one is the JSON Lines files that are there today, and this module is the one
place that knows their shapes.  When the files move behind the door the
callers do not change.

Phase two is here as the second backend.  `load_store` reads the Dolt
database at `<root>/db/` when that database exists and the JSON Lines files
when it does not, and returns the same Store either way — the same Statement
records, with the same keys, so ask and notes never learn which it was.  The
one place that knows both shapes is this module: the column maps below are
read forwards by the reader and backwards by `import_files.py`, by Ingest and
by Apply, so the directions cannot drift apart.

The write side is here too, in one section.  `dolt_act` is what an act of the
door is made of: one SQL script inside one START TRANSACTION … COMMIT, then
`dolt add -A` and one commit whose message names the act (L6, "every act of
the door is one commit with the act as its message").  Nothing above this
module builds SQL by hand — `sql_literal` escapes rather than normalises, so
a byte Owner or a source wrote goes in and the same byte comes out.  And
`wordings` is the other half of that bargain: earlier wordings have no column
anywhere, they are read out of the store's own history.

Every path inside a store is relative to that store's root (ruled
2026-08-31), so nothing here anchors on the repository.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import persons, profile

# L2: the statements Owner can discuss with.  Parked and rejected are kept but
# out; the store stays transparent about which is which.
DISCUSSABLE = {"proposed", "attested", "corrected", "conjectured"}

# conjectured is designed (L2, L4 Open 1: a statement Owner holds himself, no
# Beleg yet) and not yet written into schema.json.  The door treats it as a
# valid status so that a conjecture, once entered, is answerable; it writes
# nothing, so nothing here puts the value into the store.
DESIGNED_STATUSES = ("conjectured",)

# Reading order: what Owner can lean on first, then what is merely proposed,
# then what is kept but out of the discussable set.
STATUS_ORDER = (
    "attested",
    "corrected",
    "conjectured",
    "proposed",
    "parked",
    "rejected",
)


class StoreError(Exception):
    """The store cannot be read, or is not consistent enough to answer from."""


def default_store_root() -> Path:
    """$AUSSAGEWERK_STORE, else the profile's paths.aussagewerk_store (door/profile.py)."""
    try:
        return profile.store_root()
    except profile.ProfileError as error:
        raise StoreError(str(error)) from error


def owner_token() -> str:
    """The token of the person at the door: the profile's person.owner_token,
    or the person `--as` names from the store's list (door/persons.py)."""
    try:
        return persons.acting_token()
    except profile.ProfileError as error:
        raise StoreError(str(error)) from error


def owner_name() -> str:
    """The owner's name for labels: the profile's person.name."""
    try:
        return profile.person_name()
    except profile.ProfileError as error:
        raise StoreError(str(error)) from error


# --- reading files ----------------------------------------------------------


def read_jsonl(path: Path) -> list:
    """Every line of a JSON Lines file; a broken line is a store error."""
    out = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise StoreError(f"{path}: {error}") from error
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise StoreError(f"{path.name}:{number}: invalid JSON ({error})") from error
    return out


def read_jsonl_lenient(path: Path) -> list:
    """The same, but a broken line is skipped instead of refusing the file.

    Used for the registry files, which hold more than one record shape and
    predate the schema; a read must not fall over an old line.
    """
    out = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def is_statement_record(record) -> bool:
    """A statement record carries the sentence in `text`."""
    return isinstance(record, dict) and isinstance(record.get("text"), str)


def is_term_record(record) -> bool:
    """A staged term record carries a label and no sentence.

    The A-harvest staged its terms as `label_de` / `label_alt_de`;
    terms.jsonl uses `label` / `label_alt`.  Both are terms.
    """
    if not isinstance(record, dict) or "text" in record:
        return False
    return any(key in record for key in ("label", "label_de"))


# --- statements -------------------------------------------------------------


@dataclass(frozen=True)
class Statement:
    """One statement record together with the file it lives in.

    `home` is the file name relative to the store root.  L4 rule 5: the
    inbox is part of the store and a ruling changes a record's status where
    it lies, so the home file is bookkeeping, never state.
    """

    id: str
    home: str
    record: dict

    @property
    def text(self) -> str:
        """The sentence as it stands now; "" where the record has none."""
        return self.record.get("text") or ""

    @property
    def status(self) -> str:
        """Where Owner's rulings have brought this record (L2); "" when unset."""
        return self.record.get("status") or ""

    @property
    def kind(self) -> str:
        """The record's kind out of schema.json's closed vocabulary."""
        return self.record.get("kind") or ""

    @property
    def belege(self) -> list:
        """The Belege, skipping anything that is not one."""
        return [b for b in (self.record.get("belege") or []) if isinstance(b, dict)]

    @property
    def terms(self) -> list:
        """The term ids this statement points at, skipping non-strings."""
        return [t for t in (self.record.get("terms") or []) if isinstance(t, str)]

    @property
    def discussable(self) -> bool:
        """True where L2 lets Owner lean on this statement: parked and rejected are out."""
        return self.status in DISCUSSABLE

    @property
    def statement_links(self) -> list:
        """The links this statement carries onto other statements, as given.

        Information, never a mechanism (schema.json): nothing propagates along
        a link and nothing is defeated by one.
        """
        return [
            link
            for link in (self.record.get("statement_links") or [])
            if isinstance(link, dict)
        ]

    @property
    def derived_from(self) -> list:
        """The statements this one was derived from, in the order it names them.

        Empty for every statement that is not a derived one .
        """
        return [
            link.get("target")
            for link in self.statement_links
            if link.get("type") == DERIVED_FROM and isinstance(link.get("target"), str)
        ]

    @property
    def derivation(self) -> str:
        """How the derivation goes, in Owner's words; "" where he gave none."""
        value = self.record.get("derivation")
        return value if isinstance(value, str) else ""


def candidate_home_files(root: Path) -> list[Path]:
    """The files a statement can live in.

    statements.jsonl plus every inbox file whose name does not start with an
    underscore.  An underscore file is a derived draw pool: inbox/_moral_pool
    copies 199 records out of nine home inboxes, so every pooled id exists
    twice and treating a pool as a home would report the whole store as
    duplicated.  quarantine_H4_HELD.jsonl carries no underscore and is a
    home like any other.
    """
    files = []
    statements = root / "statements.jsonl"
    if statements.exists():
        files.append(statements)
    inbox = root / "inbox"
    if inbox.is_dir():
        files += sorted(p for p in inbox.glob("*.jsonl") if not p.name.startswith("_"))
    return files


@dataclass
class Store:
    """Everything the read side needs, loaded once."""

    root: Path
    statements: list = field(default_factory=list)
    by_id: dict = field(default_factory=dict)
    duplicates: dict = field(default_factory=dict)
    homes: list = field(default_factory=list)
    terms: dict = field(default_factory=dict)
    statuses: list = field(default_factory=list)
    negative_findings: list = field(default_factory=list)
    negatives_by_statement: dict = field(default_factory=dict)
    # Which backend answered: "files" or "dolt".  The read verbs ask it before
    # they look for anything only a database holds (segmentations).
    backend: str = "files"
    # statement id -> the belege table's position of each Beleg, in the order
    # the record lists them.  The position is half of that table's key and the
    # record does not carry it; a file store has none, and there the place in
    # the list is the position the import gives it.
    beleg_positions: dict = field(default_factory=dict)
    # The segmentations table's rows, when the database loader read them in
    # its one call; None when it did not (a file store, or a database older
    # than the table), and door/presenter.py then asks for them itself.
    segmentation_rows: list | None = None
    # The reverse of the statement links — what was derived from a premise —
    # is computed at read time by door/presenter.py and stored nowhere.

    def require_unique_ids(self) -> None:
        """Refuse to answer from a store where one id lives in two homes."""
        if not self.duplicates:
            return
        lines = [
            f"  {rid}: {', '.join(homes)}" for rid, homes in sorted(self.duplicates.items())
        ]
        raise StoreError(
            "duplicate statement ids across home files:\n" + "\n".join(lines)
        )

    def term_labels(self, statement: Statement) -> list[tuple[str, str]]:
        """(term id, label) for the statement's terms that resolve."""
        out = []
        for tid in statement.terms:
            term = self.terms.get(tid)
            if term is None:
                continue
            for label in (term.get("label"), term.get("label_alt")):
                if label:
                    out.append((tid, label))
        return out


def load_statuses(root: Path) -> list[str]:
    """The status vocabulary: schema.json plus the designed `conjectured`.

    schema.json is the only schema authority (the public system-description pages), so the values are
    read from it rather than repeated here.
    """
    path = root / "schema.json"
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise StoreError(f"{path}: {error}") from error
    try:
        values = schema["record_types"]["statement"]["vocab"]["status"]["values"]
    except (KeyError, TypeError) as error:
        raise StoreError(f"{path}: no statement status vocabulary") from error
    out = [v for v in values if isinstance(v, str)]
    for extra in DESIGNED_STATUSES:
        if extra not in out:
            out.append(extra)
    return out


def load_terms(root: Path, include_staged: bool = True) -> dict:
    """id -> {label, label_alt, home}, read leniently.

    terms.jsonl is the term index.  The staged term records inside the inbox
    (inbox_A_terms.jsonl, `label_de`/`label_alt_de`) are read too, because
    the inbox_A statements point at them and a term reference that resolves
    to nothing cannot help anyone find a statement.  They are marked by
    their home file; nothing here merges or normalises a label.
    """
    terms: dict = {}

    def take(record: dict, home: str) -> None:
        """Keep this term under its id, unless that id is already taken.

        First file wins: terms.jsonl is the index, the staged inbox terms only
        fill the gaps it leaves.  Nothing here merges or normalises a label.
        """
        tid = record.get("id")
        if not isinstance(tid, str) or tid in terms:
            return
        terms[tid] = {
            "id": tid,
            "label": record.get("label") or record.get("label_de"),
            "label_alt": record.get("label_alt") or record.get("label_alt_de"),
            "home": home,
        }

    index = root / "terms.jsonl"
    if index.exists():
        for record in read_jsonl_lenient(index):
            if isinstance(record, dict):
                take(record, index.name)
    if include_staged:
        for path in candidate_home_files(root):
            for record in read_jsonl_lenient(path):
                if is_term_record(record):
                    take(record, str(path.relative_to(root)))
    return terms


def load_negative_findings(root: Path) -> list[dict]:
    """registry/negative_findings.jsonl, read leniently.

    L6 records the debt: the findings sit in two record shapes in one file.
    One shape is keyed `kind: negative_finding` with file/query/scope/hits,
    the other `record_type: negative_finding` with a `finding_id`.  Both are
    kept as they are; the reader adds only the home file.
    """
    path = root / "registry" / "negative_findings.jsonl"
    out = []
    for record in read_jsonl_lenient(path):
        if isinstance(record, dict):
            record = dict(record)
            record["_home"] = "registry/negative_findings.jsonl"
            out.append(record)
    return out


def link_negative_findings(findings: list[dict], statement_ids: set) -> dict:
    """statement id -> the findings that name it.

    No field in the file is designated for this, so the rule is the widest
    safe one: a top-level field whose string value, or whose list of string
    values, IS a statement id of this store links the finding to that
    statement.  Checking against the loaded ids means a stray string cannot
    invent a link.  In the store as it stands today no finding names a
    statement, so this returns nothing — which is a fact about the store, not
    about the reader; L6 lists re-anchoring the registry as open debt.
    """
    links: dict = {}
    for finding in findings:
        seen = set()
        for key, value in finding.items():
            if key.startswith("_"):
                continue
            values = value if isinstance(value, list) else [value]
            for item in values:
                if isinstance(item, str) and item in statement_ids:
                    seen.add(item)
        for sid in seen:
            links.setdefault(sid, []).append(finding)
    return links


def load_store_files(root: Path) -> Store:
    """Read the whole store once: statements, terms, statuses, findings."""
    root = Path(root)
    if not root.is_dir():
        raise StoreError(f"no store at {root}")
    store = Store(root=root, statuses=load_statuses(root))
    homes = []
    for path in candidate_home_files(root):
        home = str(path.relative_to(root))
        found = 0
        for record in read_jsonl(path):
            if not is_statement_record(record):
                continue  # staged terms and anything else that is not a statement
            rid = record.get("id")
            if not isinstance(rid, str) or not rid:
                raise StoreError(f"{home}: statement record without an id")
            found += 1
            statement = Statement(id=rid, home=home, record=record)
            store.statements.append(statement)
            if rid in store.by_id:
                store.duplicates.setdefault(rid, [store.by_id[rid].home]).append(home)
            else:
                store.by_id[rid] = statement
        if found:
            homes.append(home)
    store.homes = homes
    store.terms = load_terms(root)
    store.negative_findings = load_negative_findings(root)
    store.negatives_by_statement = link_negative_findings(
        store.negative_findings, set(store.by_id)
    )
    return store


# --- rulings ----------------------------------------------------------------


def rulings_files(root: Path) -> list[Path]:
    """checks/rulings_*.jsonl — one per sitting, append-only (L4, L6).

    In a store whose phase-1 seam files are gone but whose database is there,
    the sittings table names them; the paths are then the names the files had,
    which is what a caller asks a sitting by.  Nothing reads those paths in
    that case: load_rulings takes the rulings from the table.
    """
    root = Path(root)
    checks = root / "checks"
    found = sorted(checks.glob("rulings_*.jsonl")) if checks.is_dir() else []
    if found or not has_database(root):
        return found
    return [
        root / (row.get("rulings_file") or f"checks/rulings_{row['name']}.jsonl")
        for row in dolt_rows(
            root,
            "SELECT `name`, `rulings_file` FROM `sittings` ORDER BY `name`",
            ("name", "rulings_file"),
        )
    ]


def run_name(path: Path) -> str:
    """The sitting's name: rulings_batch_02.jsonl -> batch_02."""
    return re.sub(r"^rulings_", "", path.stem)


def load_rulings_files(root: Path) -> list[dict]:
    """Every ruling of every sitting, in file order, which is the order Owner made them.

    Keys as the annotator writes them: id, response, note, corrected_text,
    relevance_override, ts.  `run` and `file` are added by the reader.
    """
    out = []
    for path in rulings_files(root):
        run = run_name(path)
        for position, record in enumerate(read_jsonl(path), 1):
            if not isinstance(record, dict):
                continue
            row = dict(record)
            row["_run"] = run
            row["_file"] = str(path.relative_to(root))
            row["_position"] = position
            out.append(row)
    return out


def load_rulings(root: Path, backend: str | None = None) -> list[dict]:
    """The rulings, from whichever backend this store keeps them in."""
    root = Path(root)
    if choose_backend(root, backend) == "dolt":
        return load_rulings_dolt(root)
    return load_rulings_files(root)


# --- the database backend (L6 phase two) ------------------------------------

# The binary, not a client library: the door talks to Dolt through the dolt
# command with JSON output (L6, "Technology").  No Python MySQL client exists
# here and none is to be added.
DOLT = (
    os.environ.get("AUSSAGEWERK_DOLT")
    or shutil.which("dolt")
    or "/opt/homebrew/bin/dolt"
)

# The database lives in one directory inside the store's folder (L6).  Every
# path inside a store is relative to that store's root, so this name is the
# only thing anyone has to know.
DB_DIR = "db"

# What Apply and Ingest sign their commits with when the store has no dolt
# identity of its own.  A commit needs an author; this one says which program
# made it, and Owner's authority is in the rulings, not in a git-shaped byline.
# The address is the profile's person.email (Contract F, F.3); without one no
# commit is made.
DOLT_NAME = "Aussagewerk door"

# column -> record field, where a statement column IS a record field.  Read
# forwards by the reader below and backwards by import_files.py: one map, so
# the two directions cannot drift.
STATEMENT_FIELDS = {
    "text": "text",
    "text_lang": "text_lang",
    "kind": "kind",
    "composition": "composition",
    "status": "status",
    "confidence": "confidence",
    "confidence_basis": "confidence_basis",
    "relevance": "relevance",
    "repair": "repair",
    "origin": "origin",
    "frage": "frage",
    "no_support_found": "no_support_found",
    "text_original": "text_original",
    "status_note": "status_note",
    "agent_note": "note",
    "statement_author": "statement_author",
    "grund": "grund",
    "derivation": "derivation",
}

# Record fields that reach the database by some other route than legacy_json:
# their own column, their own table, or a pair of columns.
STATEMENT_ELSEWHERE = set(STATEMENT_FIELDS.values()) | {
    "id",
    "belege",
    "terms",
    "merge_candidate",
}

# Beleg column -> Beleg field, same rule.  The four table columns carry the
# table Beleg's selector: a value read out of a table is referenced by table
# selector, never by flattened row text (L2).  They are NULL on a passage
# Beleg, and `beleg_from_row` leaves their keys off it entirely.
BELEG_FIELDS = {
    "doc_id": "doc_id",
    "text_start": "text_start",
    "text_end": "text_end",
    "quote": "quote",
    "table_index": "table",
    "row_header": "row",
    "column_header": "column",
    "cell_value": "value",
    "printed_pages": "printed_pages",
    "work": "work",
    "source": "source",
    "evidence_id": "evidence_id",
    "evidence_anchor": "evidence_anchor",
    "badges": "badges",
}

# The Belegwerk's verification block, as ingest writes it onto a Beleg
# (`verified`): four columns, so a query can ask what has been re-verified.
VERIFIED_FIELDS = {
    "verified_ts": "ts",
    "verified_trace": "trace_id",
    "pdf_sha256": "pdf_sha256",
    "route": "route",
}

BELEG_ELSEWHERE = set(BELEG_FIELDS.values()) | {"verified"}

STATEMENT_COLUMNS = (
    "id",
    "text",
    "text_lang",
    "kind",
    "composition",
    "status",
    "confidence",
    "confidence_basis",
    "relevance",
    "repair",
    "origin",
    "frage",
    "no_support_found",
    "merge_target_id",
    "merge_target_text",
    "text_original",
    "status_note",
    "agent_note",
    "statement_author",
    "grund",
    "derivation",
    "entered_by",
    "entered_at",
    "home_file",
    "legacy_json",
)

BELEG_COLUMNS = (
    "statement_id",
    "position",
    "doc_id",
    "text_start",
    "text_end",
    "quote",
    "table_index",
    "row_header",
    "column_header",
    "cell_value",
    "printed_pages",
    "work",
    "source",
    "evidence_id",
    "evidence_anchor",
    "verified_ts",
    "verified_trace",
    "pdf_sha256",
    "route",
    "badges",
    "legacy_json",
)

RULING_COLUMNS = (
    "sitting",
    "position",
    "statement_id",
    "response",
    "note",
    "grund",
    "corrected_text",
    "relevance_override",
    "ts",
    "applied_at",
)

# `task_file` and `served` are what Select writes when it registers a sitting:
# without them the "still open" derivation (served more than ruled) would need
# the phase-1 task file, which a store that has moved no longer has.  A
# database made before they existed gets them from `ensure_sitting_columns`.
SITTING_COLUMNS = (
    "name",
    "rulings_file",
    "task_file",
    "kind",
    "served",
    "imported_at",
    "applied_at",
)
SITTING_COLUMNS_ADDED = {"task_file": "VARCHAR(255)", "served": "INT"}

# The table Beleg's columns, added to a database made before it existed (Owner,
# 2026-09-02).  Same shape of answer as SITTING_COLUMNS_ADDED: column -> type,
# applied one ALTER at a time and only where the column is missing.
BELEG_COLUMNS_ADDED = {
    "table_index": "INT",
    "row_header": "TEXT",
    "column_header": "TEXT",
    "cell_value": "TEXT",
}

# What the migration is called in the store's history.  A schema change is a
# development act (L6) and carries its own commit, so the message says what
# changed and nothing about the act that needed it.
BELEG_COLUMNS_COMMIT = "schema: table Beleg columns"

# Who wrote the sentence as it stands : the owner token, `llm` or, since
# the evening of the same day, the owner token with `+llm` (Owner's draft,
# completed by the model);
# NULL where nobody recorded it.  Added to a database made before it existed by
# `ensure_statement_columns`, the same way as the table Beleg's columns.
#
# `grund` is the reason a ruling gives, free text : a statement
# can be rejected without an error being asserted — superseded by a better one,
# a mere example, not wanted — and `verwerfen` is that response.  It is not
# `status_note` (the door's own sentence about the ruling) and not the note
# (Owner's note on the statement); the vocabulary is open, so no check goes with
# it.  A database made before the column existed gets it here.
#
# `derivation` is how a derived statement follows from the statements it names,
# in Owner's own words .  Free text like `grund`, so no check goes
# with it either; the premises themselves are rows in `statement_links`.
STATEMENT_COLUMNS_ADDED = {
    "statement_author": "VARCHAR(16)",
    "grund": "TEXT",
    "derivation": "TEXT",
}
# Every store gets its own owner's token (person.owner_token), so the clauses
# are built.
def statement_author_check() -> str:
    owner = owner_token()
    return (
        "ALTER TABLE `statements` ADD CONSTRAINT `statements_statement_author_vocab` "
        f"CHECK (`statement_author` IS NULL OR `statement_author` IN "
        f"('{owner}', 'llm', '{owner}+llm'));\n"
    )


STATEMENT_AUTHOR_DROP_CHECK = (
    "ALTER TABLE `statements` DROP CONSTRAINT `statements_statement_author_vocab`;\n"
)
# The check that belongs with a column, where one does: a column whose values
# are a closed vocabulary carries its check into the migrated store, and an
# open one (grund) carries none.
STATEMENT_COLUMN_CHECKS = {"statement_author": statement_author_check}
STATEMENT_COLUMNS_COMMIT = (
    "schema: statements columns statement_author, grund, derivation"
)
STATEMENT_AUTHOR_VOCAB_COMMIT = "schema: statement_author vocab mz+llm"

# The rulings table's half of the same change : the ruling's
# own reason beside Owner's note, and `verwerfen` in the response vocabulary.  A
# database made before them gets the column and the wider check from
# `ensure_ruling_columns`, each as its own commit.
RULING_COLUMNS_ADDED = {"grund": "TEXT"}
RULING_RESPONSE_CHECK = (
    "ALTER TABLE `rulings` ADD CONSTRAINT `rulings_response_vocab` CHECK ("
    "`response` IN ('ja', 'korrigieren', 'fehler_a', 'fehler_b', 'verwerfen', "
    "'park', 'skip'));\n"
)
RULING_RESPONSE_DROP_CHECK = (
    "ALTER TABLE `rulings` DROP CONSTRAINT `rulings_response_vocab`;\n"
)
RULING_RESPONSE_NEWEST_VALUE = "'verwerfen'"
# The links table, for a database made before it existed .  The
# same DDL schema.sql gives a fresh store; kept here as one string because a
# migration adds a whole table rather than a column, and store.py must not
# import the module that reads schema.sql (it imports this one).
STATEMENT_LINK_TABLE = """\
CREATE TABLE `statement_links` (
  `statement_id` VARCHAR(64) NOT NULL,
  `position`     INT         NOT NULL,
  `type`         VARCHAR(32) NOT NULL,
  `target_id`    VARCHAR(64) NOT NULL,
  PRIMARY KEY (`statement_id`, `position`),
  CONSTRAINT `statement_links_statement` FOREIGN KEY (`statement_id`)
    REFERENCES `statements` (`id`) ON DELETE CASCADE,
  CONSTRAINT `statement_links_type_vocab` CHECK (
    `type` IN ('supports', 'qualifies', 'contradicts', 'derived_from')
  )
);
CREATE INDEX `statement_links_target` ON `statement_links` (`target_id`);
"""
STATEMENT_LINK_TABLE_COMMIT = "schema: statement_links table"

SEGMENTATION_TABLE = """\
CREATE TABLE `segmentations` (
  `id`                  VARCHAR(64) NOT NULL,
  `statement_id`        VARCHAR(64) NOT NULL,
  `approval_state`      VARCHAR(16) NOT NULL,
  `schema_version`      INT         NOT NULL,
  `payload`             JSON        NOT NULL,
  `statement_text_hash` CHAR(64)    NOT NULL,
  `created_by`          VARCHAR(16) NOT NULL,
  `created_at`          VARCHAR(40) NOT NULL,
  `updated_by`          VARCHAR(16) NOT NULL,
  `updated_at`          VARCHAR(40) NOT NULL,
  `origin`              TEXT,
  PRIMARY KEY (`id`),
  CONSTRAINT `segmentations_statement` FOREIGN KEY (`statement_id`)
    REFERENCES `statements` (`id`),
  CONSTRAINT `segmentations_approval_state_vocab` CHECK (
    `approval_state` IN ('draft', 'proposed', 'attested')
  ),
  CONSTRAINT `segmentations_schema_version_positive` CHECK (`schema_version` > 0),
  CONSTRAINT `segmentations_created_by_vocab` CHECK (`created_by` IN ('agent', '{owner}')),
  CONSTRAINT `segmentations_updated_by_vocab` CHECK (`updated_by` IN ('agent', '{owner}'))
);
CREATE INDEX `segmentations_statement_schema`
  ON `segmentations` (`statement_id`, `schema_version`);
"""
SEGMENTATION_TABLE_COMMIT = "schema: segmentations table"

RULING_COLUMNS_COMMIT = "schema: rulings.grund column"
RULING_RESPONSE_VOCAB_COMMIT = "schema: rulings response vocab verwerfen"
TERM_COLUMNS = ("id", "label", "label_alt", "definition_beleg", "status", "source_file", "legacy_json")
STATEMENT_TERM_COLUMNS = ("statement_id", "term_id")

# schema.json's `statement_links`, as rows: the link stands on the statement
# that carries it and points outwards, in the order the ingestion gave.
STATEMENT_LINK_COLUMNS = ("statement_id", "position", "type", "target_id")

SEGMENTATION_COLUMNS = (
    "id",
    "statement_id",
    "approval_state",
    "schema_version",
    "payload",
    "statement_text_hash",
    "created_by",
    "created_at",
    "updated_by",
    "updated_at",
    "origin",
)


def segmentations_query(where: str = "", order: str = "`id`") -> str:
    """The one SELECT over the segmentations table, for the loader and for
    door/segmentations.py alike, so both ask the same question."""
    query = "SELECT " + ", ".join(f"`{c}`" for c in SEGMENTATION_COLUMNS)
    query += " FROM `segmentations`"
    if where:
        query += " WHERE " + where
    return query + " ORDER BY " + order


# The link type a derived statement's premises are named by .
DERIVED_FROM = "derived_from"
NEGATIVE_COLUMNS = (
    "id",
    "kind",
    "claim",
    "query",
    "scope",
    "hits",
    "statement_id",
    "recorded_at",
    "raw",
)


def database_dir(root: Path) -> Path:
    """`<root>/db` — the one directory the database lives in (L6)."""
    return Path(root) / DB_DIR


def has_database(root: Path) -> bool:
    """True when this store keeps its facts in the database, not in files."""
    return (database_dir(root) / ".dolt").is_dir()


def choose_backend(root: Path, backend: str | None = None) -> str:
    """"dolt" or "files".

    The store says which it is: the database is there or it is not.  A caller
    may name one (import-files --verify reads both to compare them), and
    AUSSAGEWERK_BACKEND forces one for a whole run.
    """
    named = backend or os.environ.get("AUSSAGEWERK_BACKEND")
    if named in ("dolt", "files"):
        if named == "dolt" and not has_database(root):
            raise StoreError(f"no database at {database_dir(root)}")
        return named
    if named:
        raise StoreError(f"unknown backend {named!r}: dolt or files")
    return "dolt" if has_database(root) else "files"


def require_file_write_backend(root: Path, act: str) -> None:
    """Refuse to write the phase-1 files when the store is the database.

    Once `<root>/db` holds the store, every read answers from it and the JSON
    Lines files beside it are a copy nobody looks at.  A write into them would
    land nowhere: the next read would not see it, and file and database would
    drift apart without either side being able to say so.  That is the one
    failure a store cannot report on itself.

    Ingest and Apply no longer meet this refusal: over a database they take
    the database write path instead (`dolt_act`), and only their FILE path
    calls this.  It stays because the two paths must never be confused — the
    day one of them is reached by mistake, this is what says so.

    Select is not among them either: it writes the sitting's seam files under
    checks/ and no record (L6, "the seams: JSON Lines files").
    """
    if choose_backend(root) != "dolt":
        return
    raise StoreError(
        f"{act}: the store is the database now ({database_dir(root)}), so the phase-1 "
        f"file write path is not the one to take. {act} writes the database; reaching "
        "this refusal means it did not."
    )


def dolt(root: Path, args: list[str], script: str | None = None) -> subprocess.CompletedProcess:
    """One dolt call inside the store's database directory.

    A script goes in on stdin: `dolt sql --file` prints a progress bar onto
    stdout and would mix it into what a caller reads back.
    """
    where = database_dir(root)
    try:
        done = subprocess.run(
            [DOLT] + args,
            cwd=str(where),
            input=script,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise StoreError(f"the dolt binary at {DOLT} did not run: {error}") from error
    if done.returncode != 0:
        message = (done.stderr or done.stdout or "").strip()
        raise StoreError(f"dolt {' '.join(args[:2])} failed: {message}")
    return done


def dolt_rows(root: Path, query: str, columns=None) -> list[dict]:
    """One query, its rows as dicts.  JSON columns come back already parsed.

    Dolt's JSON output LEAVES OUT a column that is NULL rather than writing
    null: a row of nothing but NULLs comes back as `{}`.  Give `columns` and
    every one of them is there, None where the value was NULL, so a caller can
    read a row by subscript without learning that quirk.
    """
    done = dolt(root, ["sql", "-q", query, "-r", "json"])
    text = (done.stdout or "").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise StoreError(f"dolt answered something that is not JSON: {error}") from error
    return rows_with_columns(payload.get("rows") or [], columns)


def rows_with_columns(rows: list, columns=None) -> list[dict]:
    """Every row with every one of `columns`, None where Dolt left a NULL out."""
    if columns is None:
        return rows
    return [{column: row.get(column) for column in columns} for row in rows]


def dolt_result_sets(root: Path, queries: list[str], columns: list) -> list[list[dict]]:
    """Several SELECTs in one dolt call: one list of rows per query, in order.

    Every dolt call is a process of its own and costs about 85 ms before it
    reads a row; a whole-store read asked in seven calls spent nearly all its
    time starting them.  Asked as one script, Dolt answers each statement with
    one JSON object, in order: `{"rows": [...]}`, or `{}` for a statement
    that found nothing.  `columns` holds, per query, what `dolt_rows` takes:
    None for the rows as printed, or the columns every row must carry.  Dolt
    stops at the first statement that fails, and then the whole call fails.
    """
    done = dolt(root, ["sql", "-q", "; ".join(queries), "-r", "json"])
    text = done.stdout or ""
    decoder = json.JSONDecoder()
    payloads, at = [], 0
    while True:
        while at < len(text) and text[at].isspace():
            at += 1
        if at >= len(text):
            break
        try:
            payload, at = decoder.raw_decode(text, at)
        except json.JSONDecodeError as error:
            raise StoreError(f"dolt answered something that is not JSON: {error}") from error
        payloads.append(payload)
    if len(payloads) != len(queries) or not all(isinstance(p, dict) for p in payloads):
        raise StoreError(f"dolt answered {len(payloads)} result sets for {len(queries)} queries")
    return [
        rows_with_columns(payload.get("rows") or [], wanted)
        for payload, wanted in zip(payloads, columns)
    ]


def dolt_script(root: Path, script: str) -> None:
    """A whole SQL script, on stdin.  Dolt stops at the first error."""
    dolt(root, ["sql"], script=script)


def sql_literal(value) -> str:
    """One Python value as a MySQL literal.

    Everything Owner or a source wrote goes through here, so it escapes rather
    than normalises: a byte in, the same byte out.
    """
    if value is None:
        return "NULL"
    if value is True:
        return "TRUE"
    if value is False:
        return "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    out = []
    for char in value:
        if char == "\\":
            out.append("\\\\")
        elif char == "'":
            out.append("\\'")
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif char == "\x00":
            out.append("\\0")
        elif char == "\x1a":
            out.append("\\Z")
        else:
            out.append(char)
    return "'" + "".join(out) + "'"


def sql_json(value) -> str:
    """A JSON column's literal; NULL where there is nothing to store."""
    if value is None:
        return "NULL"
    return sql_literal(json.dumps(value, ensure_ascii=False))


def as_bool(value):
    """Dolt returns BOOLEAN as 1 or 0; the record had true or false."""
    if value is None:
        return None
    return bool(value)


# --- writing the database: one act, one transaction, one commit (L6) --------

# Which columns hold JSON.  A JSON column takes a JSON document as its
# literal, so it goes through sql_json; everything else through sql_literal.
JSON_COLUMNS = {
    "statements": {"legacy_json"},
    "belege": {"printed_pages", "badges", "legacy_json"},
    "terms": {"definition_beleg", "legacy_json"},
    "negative_findings": {"raw"},
    "rulings": set(),
    "sittings": set(),
    "statement_terms": set(),
    "statement_links": set(),
    "segmentations": {"payload"},
}


def values_sql(table: str, columns, row: dict) -> str:
    """One row as a VALUES tuple: JSON columns as JSON documents, the rest escaped."""
    parts = []
    for column in columns:
        value = row.get(column)
        if column in JSON_COLUMNS[table]:
            parts.append(sql_json(value))
        else:
            parts.append(sql_literal(value))
    return "(" + ", ".join(parts) + ")"


def insert_statements(table: str, columns, rows: list, chunk: int = 250) -> list[str]:
    """Multi-row INSERTs, chunked.

    One statement per row costs a round through Dolt's storage layer each: a
    thousand single INSERTs take four seconds where one thousand-row INSERT
    takes a tenth of one.  So every write is a few large statements.
    """
    if not rows:
        return []
    head = f"INSERT INTO `{table}` (" + ", ".join(f"`{c}`" for c in columns) + ") VALUES\n"
    out, batch, size = [], [], 0
    for row in rows:
        text = values_sql(table, columns, row)
        if batch and (len(batch) >= chunk or size + len(text) > 400_000):
            out.append(head + ",\n".join(batch) + ";")
            batch, size = [], 0
        batch.append(text)
        size += len(text)
    if batch:
        out.append(head + ",\n".join(batch) + ";")
    return out


def upsert_sql(table: str, columns, rows: list, update: tuple | list) -> str:
    """Rows inserted, or — where the key is taken — updated in the named columns.

    The sittings row is written twice in a sitting's life, by Select and by
    Apply, and each of them knows only its own half; naming the columns to
    update keeps the other half as it was.  A rulings row the import already
    laid down with `applied_at` NULL is the same act, now carried onto the
    records: Apply stamps that row rather than laying a second one beside it,
    and the earlier state of the row is in the history like every other.
    """
    head = f"INSERT INTO `{table}` (" + ", ".join(f"`{c}`" for c in columns) + ") VALUES\n"
    body = ",\n".join(values_sql(table, columns, row) for row in rows)
    tail = ", ".join(f"`{c}` = VALUES(`{c}`)" for c in update)
    return head + body + "\nON DUPLICATE KEY UPDATE " + tail + ";"


def update_sql(table: str, values: dict, where: dict) -> str:
    """One UPDATE, its values escaped the way an INSERT's are."""
    sets = ", ".join(
        f"`{column}` = "
        + (sql_json(value) if column in JSON_COLUMNS[table] else sql_literal(value))
        for column, value in values.items()
    )
    tests = " AND ".join(f"`{column}` = {sql_literal(value)}" for column, value in where.items())
    return f"UPDATE `{table}` SET {sets} WHERE {tests};"


def delete_sql(table: str, where: dict) -> str:
    """One DELETE, its keys escaped the way an UPDATE's are.

    Nothing above this module builds SQL by hand, so the row a Beleg is
    detached by gets its statement here.  L4's Never list forbids deleting a
    record — a wrong statement stays, rejected with its reason — and no caller
    of this may point it at `statements`; what the door detaches is one Beleg
    from one statement, on Owner's word, and the row it was is in the history.
    """
    tests = " AND ".join(f"`{column}` = {sql_literal(value)}" for column, value in where.items())
    if not tests:
        raise StoreError("a DELETE without a WHERE is not an act of this door")
    return f"DELETE FROM `{table}` WHERE {tests};"


def dolt_email() -> str:
    """The profile's person.email; without it the door refuses to commit."""
    try:
        return profile.person_email()
    except profile.ProfileError as error:
        raise StoreError(str(error)) from error


def dolt_author(root: Path | None = None) -> str:
    """The byline every act of the door signs with.

    A commit needs an author; this one says which program made it.  Owner's
    authority is in the rulings table, never in a git-shaped byline, so the
    door signs its own acts and the identity is the same one the import used.
    Asked before anything is written, so a missing address leaves the store
    as it was.

    A store with a list of persons (door/persons.py) is signed by the person
    acting, name and address from the list, and refuses anyone not on it.
    """
    if root is not None:
        try:
            acting = persons.person(root)
        except profile.ProfileError as error:
            raise StoreError(str(error)) from error
        if acting is not None:
            return persons.signature(acting)
    return f"{DOLT_NAME} <{dolt_email()}>"


def dolt_head(root: Path) -> dict:
    """The commit at HEAD: hash, message, date.  Read through SQL, not `dolt log`."""
    rows = dolt_rows(
        root,
        "SELECT `commit_hash`, `message`, `date` FROM `dolt_log` LIMIT 1",
        ("commit_hash", "message", "date"),
    )
    return rows[0] if rows else {}


def dolt_act(root: Path, sql_script: str, commit_message: str) -> dict:
    """One act of the door: one transaction, then one commit (L6).

    Dolt autocommits statement by statement, so everything an act writes goes
    inside one START TRANSACTION … COMMIT: an error takes the whole act with
    it and the store stays exactly as it was.  The script goes in on stdin and
    never through `--file`, which prints a progress bar into the caller's
    output.

    Then `dolt add -A` and one commit whose message names the act — "every act
    of the door is one commit with the act as its message" (L6).  Returns the
    commit it made.

    The last thing an act does is `after_act`, the backup: the act is in the
    database by then, so nothing the backup does or fails to do can change it.
    """
    body = (sql_script or "").strip()
    if not body:
        raise StoreError("an act with nothing to write is not an act")
    author = dolt_author(root)
    dolt_script(root, "START TRANSACTION;\n" + body + "\nCOMMIT;\n")
    dolt(root, ["add", "-A"])
    dolt(root, ["commit", "-m", commit_message, "--author", author])
    head = dolt_head(root)
    after_act(root, commit_message)
    return head


# --- the backup after every act  ----------------------------
#
# L6: the store is its own history, and "a copy of it or a push to a backup
# remote is the backup".  Owner named the two copies.  One is a plain SQL dump of
# the database, written into the repository and committed, so GitHub carries
# the content and anything that reads SQL can read the store.  The other is the
# database's own history, pushed to a Dolt remote in an owner-configured local backup folder.
#
# Neither is authority.  The database in `<root>/db` is where every fact lives
# (L6); git is not part of the design, so the dump is a mirror and never a
# second store.  Nothing reads the dump back, and nothing here ever writes into
# the database.
#
# Every step is tolerant, and that is the point: when `after_act` runs, the act
# is already committed in Dolt.  A dump that fails, a repository that is not
# there, a backup path that is not mounted — each is one warning line, and the act
# stands.  A backup that could refuse an act would be worse than no backup.
# The lines go to stderr so that a `--json` run's stdout stays JSON.

# Beside `db/`, inside the store, not ignored by git.
DUMP_FILE = "aussagewerk.sql"

# The name the door looks for; `aussagewerk backup --init PATH` adds it.
BACKUP_REMOTE = "backup"

# The dump commit's author.  Not Owner and not the door's Dolt byline: this commit
# says only that a program mirrored the database, and it must never look like
# Owner signing content .
GIT_AUTHOR = "aussagewerk door <door@aussagewerk.local>"


def dump_file(root: Path) -> Path:
    """`<root>/aussagewerk.sql` — the SQL mirror, beside the database."""
    return Path(root) / DUMP_FILE


def git(where: Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    """One git call in `where`.  A non-zero exit is a StoreError with git's words.

    `check=False` for the calls whose non-zero exit is an answer rather than a
    failure — `check-ignore` says "not ignored" that way.
    """
    try:
        done = subprocess.run(
            ["git"] + args, cwd=str(where), capture_output=True, text=True
        )
    except OSError as error:
        raise StoreError(f"git did not run: {error}") from error
    if check and done.returncode != 0:
        message = (done.stderr or done.stdout or "").strip()
        raise StoreError(f"git {' '.join(args[:2])} failed: {message}")
    return done


def git_repository(root: Path) -> Path | None:
    """The repository the store lies in, or None when it lies in none.

    Asked from the store root, and the answer is checked to actually contain
    the dump: a store outside every repository must not have its dump
    committed into some repository that merely happens to be an ancestor of
    the process's working directory.
    """
    root = Path(root).resolve()
    try:
        done = git(root, ["rev-parse", "--show-toplevel"])
    except StoreError:
        return None
    top = Path((done.stdout or "").strip()).resolve()
    try:
        dump_file(root).resolve().relative_to(top)
    except ValueError:
        return None
    return top


def write_dump(root: Path) -> dict:
    """`dolt dump -r sql -f -fn <root>/aussagewerk.sql`, written in one step.

    Two dumps of the same working set are byte-identical: the dump carries no
    timestamp, no version line and nothing else that moves on its own — the
    tables come in name order, the rows in primary-key order, and every table
    of this schema has a primary key.  So there is nothing to strip, and
    `changed` below is a true answer about the data, not about the clock.  The
    one machine-dependent line is the first, `CREATE DATABASE ... \\`db\\``,
    and `db` is the fixed directory name a store's database lives in (L6).

    Dolt writes the dump executable; it goes into git as an ordinary file.
    The temporary name has to end in `.sql`: `dolt dump -fn` appends the
    format's extension to a name that does not, and would then write beside the
    file this function reads back.
    """
    root = Path(root)
    target = dump_file(root)
    before = target.read_bytes() if target.is_file() else None
    handle, tmp = tempfile.mkstemp(dir=str(root), prefix=DUMP_FILE + ".", suffix=".tmp.sql")
    os.close(handle)
    try:
        dolt(root, ["dump", "-r", "sql", "-f", "-fn", tmp])
        after = Path(tmp).read_bytes()
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return {
        "path": str(target),
        "bytes": len(after),
        "changed": before != after,
        "first_run": before is None,
    }


def dump_of_working_set(root: Path) -> bytes:
    """The dump this store's working set would produce, written nowhere.

    For `backup --status`, which answers whether the dump on disk is current
    and must not write into the store to find out: the temporary file is in the
    system's temporary directory, never in the store.
    """
    with tempfile.TemporaryDirectory() as where:
        target = Path(where) / DUMP_FILE
        dolt(root, ["dump", "-r", "sql", "-f", "-fn", str(target)])
        return target.read_bytes()


def git_commit_dump(root: Path, message: str) -> dict:
    """Commit the dump, and only the dump, into the repository the store lies in.

    The pathspec on the commit is what makes "only the dump" true: whatever
    else is staged in that repository stays staged and is not carried into this
    commit.  Nothing is ever pushed here — git carries the content to GitHub
    when Owner pushes, and never on the door's initiative.
    """
    root = Path(root)
    top = git_repository(root)
    if top is None:
        return {"repository": None, "committed": False, "reason": "not inside a git repository"}
    target = dump_file(root)
    relative = str(target.resolve().relative_to(top))
    if git(top, ["check-ignore", "-q", relative], check=False).returncode == 0:
        return {
            "repository": str(top),
            "committed": False,
            "reason": f"{relative} is ignored by git; the dump cannot be committed",
        }
    if not git(top, ["status", "--porcelain", "--", relative]).stdout.strip():
        return {"repository": str(top), "committed": False, "reason": "unchanged since HEAD"}
    git(top, ["add", "--", relative])
    acting = persons.person(root)
    git(
        top,
        [
            "commit",
            "-m",
            f"dump after act: {message}",
            "--author",
            persons.signature(acting) if acting is not None else GIT_AUTHOR,
            "--",
            relative,
        ],
    )
    commit = git(top, ["rev-parse", "--short", "HEAD"]).stdout.strip()
    return {"repository": str(top), "committed": True, "commit": commit, "file": relative}


def backup_remote(root: Path) -> dict | None:
    """The remote named `backup`, with its URL — or None when there is none.

    Read out of `dolt_remotes` rather than parsed out of `dolt remote -v`: the
    URL the owner named may contain spaces (a folder such as "My Backups"), and a column is not a line to
    split.  Same reason `dolt_head` reads SQL instead of `dolt log`.
    """
    rows = dolt_rows(
        root,
        f"SELECT `name`, `url` FROM `dolt_remotes` WHERE `name` = {sql_literal(BACKUP_REMOTE)}",
        ("name", "url"),
    )
    return rows[0] if rows else None


def current_branch(root: Path) -> str:
    """The branch the store is on, from SQL rather than from `dolt branch`."""
    rows = dolt_rows(root, "SELECT active_branch() AS `branch`", ("branch",))
    return (rows[0]["branch"] if rows else None) or "main"


def remote_head(root: Path, branch: str) -> dict:
    """What the remote held at the last push, out of the remote-tracking branch.

    Read without touching the remote: `backup --status` writes nothing, not
    even the remote-tracking refs a fetch would move.  So this is "as last
    pushed", which is what a backup is asked about anyway.
    """
    rows = dolt_rows(
        root,
        "SELECT `hash`, `latest_commit_message`, `latest_commit_date` FROM "
        "`dolt_remote_branches` WHERE `name` = "
        + sql_literal(f"remotes/{BACKUP_REMOTE}/{branch}"),
        ("hash", "latest_commit_message", "latest_commit_date"),
    )
    return rows[0] if rows else {}


def remote_url(path) -> str:
    """`file://<absolute path>` — the form Dolt takes for a local remote.

    Spaces in the path go in as spaces: Dolt takes the URL as given
    for `remote add`, `push` and `clone` (percent-encoded works too, and Dolt
    decodes it, but then `dolt remote -v` shows a path Owner cannot paste).
    """
    return "file://" + str(Path(path).expanduser().resolve())


def push_backup(root: Path) -> dict:
    """Push the database's history to the `backup` remote, if there is one."""
    remote = backup_remote(root)
    if remote is None:
        return {"remote": None, "pushed": False}
    branch = current_branch(root)
    done = dolt(root, ["push", BACKUP_REMOTE, branch])
    # Dolt writes a progress line and then what it did; the last line is the
    # answer ("* [new branch] main -> main", "Everything up-to-date").
    said = [
        line.strip()
        for line in ((done.stdout or "") + (done.stderr or "")).splitlines()
        if line.strip()
    ]
    return {
        "remote": BACKUP_REMOTE,
        "url": remote["url"],
        "branch": branch,
        "pushed": True,
        "said": said[-1].replace("- Uploading...", "").strip() if said else "",
    }


def after_act(root: Path, message: str, out=None) -> dict:
    """The backup, after the act is already in the database: dump, commit, push.

    Three steps, each reported on its own line and each tolerant of its own
    failure.  Returns what happened, so a caller can say more; prints, so that
    an act never backs up silently.
    """
    out = sys.stderr if out is None else out
    report: dict = {"message": message, "lines": []}

    def say(line: str) -> None:
        report["lines"].append(line)
        print(line, file=out)

    def step(name: str, work) -> None:
        try:
            report[name] = dict(work(), ok=True)
        except Exception as error:  # a backup never undoes or refuses an act
            report[name] = {"ok": False, "error": str(error)}
            say(f"backup: WARNING {name} failed: {error}")

    step("dump", lambda: write_dump(root))
    if report["dump"]["ok"]:
        size = report["dump"]["bytes"] / 1024
        state = "new" if report["dump"]["first_run"] else (
            "changed" if report["dump"]["changed"] else "unchanged"
        )
        say(f"backup: dump {DUMP_FILE} · {size:.1f} KiB · {state}")

    step("git", lambda: git_commit_dump(root, message))
    git_said = report["git"]
    if git_said.get("ok"):
        if git_said["committed"]:
            say(f"backup: git commit {git_said['commit']} · {git_said['file']}")
        else:
            say(f"backup: git — nothing committed ({git_said['reason']})")

    step("push", lambda: push_backup(root))
    push_said = report["push"]
    if push_said.get("ok"):
        if push_said["pushed"]:
            tail = f" · {push_said['said']}" if push_said["said"] else ""
            say(f"backup: push {BACKUP_REMOTE} {push_said['branch']} — pushed{tail}")
        else:
            say(
                f"backup: push — no remote named {BACKUP_REMOTE!r}; "
                "`aussagewerk backup --init PATH` adds one"
            )
    return report


def dolt_columns(root: Path, table: str) -> list[str]:
    """The column names a table has right now."""
    return [
        row["Field"]
        for row in dolt_rows(root, f"DESCRIBE `{table}`", ("Field",))
        if row.get("Field")
    ]


def columns_in_information_schema(root: Path, table: str) -> set:
    """The column names this database's own catalogue lists for a table.

    Asked of `information_schema.columns` rather than of DESCRIBE, because a
    migration must be able to ask "is this column there?" without a statement
    that fails when it is not.  The answer is scoped to this database, so a
    table of the same name in another one cannot answer for it.
    """
    rows = dolt_rows(
        root,
        "SELECT `COLUMN_NAME` FROM `information_schema`.`columns` "
        "WHERE `TABLE_SCHEMA` = DATABASE() AND `TABLE_NAME` = " + sql_literal(table),
        ("COLUMN_NAME",),
    )
    return {row["COLUMN_NAME"] for row in rows if row.get("COLUMN_NAME")}


def ensure_beleg_columns(root: Path) -> list[str]:
    """Add the table Beleg's four columns to a database made without them.

    A development act with its own commit (L6: "every schema change is a
    commit"), and idempotent: the catalogue is asked first, so a store that
    already has the columns is not written to at all and no commit is made.
    It runs before an act rather than inside one — DDL commits implicitly in
    Dolt and cannot ride in the act's transaction — and the act that follows
    carries its own backup, which then mirrors the schema change with it.
    """
    author = dolt_author(root)
    have = columns_in_information_schema(root, "belege")
    added = []
    for column, kind in BELEG_COLUMNS_ADDED.items():
        if column not in have:
            dolt_script(root, f"ALTER TABLE `belege` ADD COLUMN `{column}` {kind};\n")
            added.append(column)
    if added:
        dolt(root, ["add", "-A"])
        dolt(root, ["commit", "-m", BELEG_COLUMNS_COMMIT, "--author", author])
    return added


def ensure_statement_columns(root: Path) -> list[str]:
    """Add `statement_author` and `grund` to a database made before them.

    Same shape as `ensure_beleg_columns`: a development act with its own
    commit, idempotent, asked of the catalogue first, run before an act
    because DDL cannot ride inside the act's transaction.  The vocabulary
    check goes in with the column that has one, so the migrated store refuses
    what a fresh one refuses; `grund` is free text and carries none.
    """
    author = dolt_author(root)
    have = columns_in_information_schema(root, "statements")
    added = []
    for column, kind in STATEMENT_COLUMNS_ADDED.items():
        if column not in have:
            check = STATEMENT_COLUMN_CHECKS.get(column)
            dolt_script(
                root,
                f"ALTER TABLE `statements` ADD COLUMN `{column}` {kind};\n"
                + (check() if check else ""),
            )
            added.append(column)
    if added:
        dolt(root, ["add", "-A"])
        dolt(root, ["commit", "-m", STATEMENT_COLUMNS_COMMIT, "--author", author])
    # The vocabulary grew on the evening of 2026-09-03 (mz+llm).  A store whose
    # check still names the old two values gets the check replaced, as its own
    # commit, before the act that would write the third value.  A store made
    # for another owner token is refused, never re-checked: its rows keep theirs.
    owner = owner_token()
    ddl = create_table_ddl(root, "statements") if "statement_author" in have else ""
    if ddl and f"'{owner}'" not in ddl:
        raise StoreError(
            f"this store was not made for the owner token {owner!r} (person.owner_token "
            "in the profile); its checks name another — nothing was written"
        )
    if ddl and f"'{owner}+llm'" not in ddl:
        dolt_script(root, STATEMENT_AUTHOR_DROP_CHECK + statement_author_check())
        dolt(root, ["add", "-A"])
        dolt(root, ["commit", "-m", STATEMENT_AUTHOR_VOCAB_COMMIT, "--author", author])
        added.append("statement_author vocab (mz+llm)")
    return added


def tables_in_information_schema(root: Path) -> set:
    """The table names this database's own catalogue lists.

    The counterpart of `columns_in_information_schema`, for a migration that
    adds a whole table: it must be able to ask "is this table there?" without
    a statement that fails when it is not.
    """
    rows = dolt_rows(
        root,
        "SELECT `TABLE_NAME` FROM `information_schema`.`tables` "
        "WHERE `TABLE_SCHEMA` = DATABASE()",
        ("TABLE_NAME",),
    )
    return {row["TABLE_NAME"] for row in rows if row.get("TABLE_NAME")}


def ensure_statement_link_table(root: Path) -> list[str]:
    """Create `statement_links` in a database made before it existed.

    The same shape as the column migrations above: a development act with its
    own commit (L6: "every schema change is a commit"), idempotent, asked of
    the catalogue first, and run before an act because DDL commits implicitly
    in Dolt and cannot ride inside the act's transaction.  It touches no data
    — a store that already has the table is not written to at all.
    """
    if "statement_links" in tables_in_information_schema(root):
        return []
    author = dolt_author(root)
    dolt_script(root, STATEMENT_LINK_TABLE)
    dolt(root, ["add", "-A"])
    dolt(root, ["commit", "-m", STATEMENT_LINK_TABLE_COMMIT, "--author", author])
    return ["statement_links"]


def ensure_segmentation_table(root: Path) -> list[str]:
    """Create the draft-segmentation table before its first write.

    Reads never migrate.  Like the existing table migrations this is an
    idempotent development act with its own Dolt commit.
    """
    if "segmentations" in tables_in_information_schema(root):
        return []
    author = dolt_author(root)
    dolt_script(root, SEGMENTATION_TABLE.replace("{owner}", owner_token()))
    dolt(root, ["add", "-A"])
    dolt(root, ["commit", "-m", SEGMENTATION_TABLE_COMMIT, "--author", author])
    return ["segmentations"]


def ensure_ruling_columns(root: Path) -> list[str]:
    """Add `grund` and the `verwerfen` response to a rulings table without them.

    The same shape as `ensure_statement_columns`, for the other table one
    ruling writes: the column first, then the response check widened where it
    still names only the six responses of the earlier rubric .
    Idempotent, one commit per change, and it touches no data — a store that
    already has both is not written to at all.
    """
    author = dolt_author(root)
    have = columns_in_information_schema(root, "rulings")
    added = []
    for column, kind in RULING_COLUMNS_ADDED.items():
        if column not in have:
            dolt_script(root, f"ALTER TABLE `rulings` ADD COLUMN `{column}` {kind};\n")
            added.append(column)
    if added:
        dolt(root, ["add", "-A"])
        dolt(root, ["commit", "-m", RULING_COLUMNS_COMMIT, "--author", author])
    if RULING_RESPONSE_NEWEST_VALUE not in create_table_ddl(root, "rulings"):
        dolt_script(root, RULING_RESPONSE_DROP_CHECK + RULING_RESPONSE_CHECK)
        dolt(root, ["add", "-A"])
        dolt(root, ["commit", "-m", RULING_RESPONSE_VOCAB_COMMIT, "--author", author])
        added.append("response vocab (verwerfen)")
    return added


def create_table_ddl(root: Path, table: str) -> str:
    """The DDL Dolt shows for a table, as one string; the check clauses are in it."""
    rows = dolt_rows(root, f"SHOW CREATE TABLE `{table}`")
    if not rows:
        return ""
    return "\n".join(str(value) for value in rows[0].values())


def ensure_sitting_columns(root: Path) -> list[str]:
    """Add `task_file` and `served` to a database made before they existed.

    A schema change is a development act (L6) and DDL commits implicitly in
    Dolt, so it cannot ride inside an act's transaction; it runs before one and
    is swept into that act's commit by `dolt add -A`.  Returns the columns it
    added, so the act can say so.
    """
    have = set(dolt_columns(root, "sittings"))
    added = []
    for column, kind in SITTING_COLUMNS_ADDED.items():
        if column not in have:
            dolt_script(root, f"ALTER TABLE `sittings` ADD COLUMN `{column}` {kind};\n")
            added.append(column)
    return added


# What the door writes into `home_file` for a record that never lived in a
# phase-1 file.  The column is provenance, never state (L4 rule 5).
DOOR_HOME = "door"


def statement_row_from_record(
    record: dict, entered_by: str, entered_at: str, home_file: str = DOOR_HOME
) -> dict:
    """One record in the door's own shape, as a row of `statements`.

    The same map the reader reads forwards (STATEMENT_FIELDS), read backwards,
    so a record written by Ingest or Apply comes back out of the database the
    way it went in.  legacy_json stays empty: it is the import's holding pen
    for fields that had no column, and the door writes no field that has none.
    """
    row = {column: None for column in STATEMENT_COLUMNS}
    row["id"] = record["id"]
    for column, name in STATEMENT_FIELDS.items():
        row[column] = record.get(name)
    merge = record.get("merge_candidate")
    if isinstance(merge, dict):
        row["merge_target_id"] = merge.get("target_id")
        row["merge_target_text"] = merge.get("target_text")
    row["entered_by"] = entered_by
    row["entered_at"] = entered_at
    row["home_file"] = home_file
    return row


def beleg_row_from_record(statement_id: str, position: int, beleg: dict) -> dict:
    """One Beleg as a row of `belege`, verification block spread over its columns."""
    row = {column: None for column in BELEG_COLUMNS}
    row["statement_id"] = statement_id
    row["position"] = position
    for column, name in BELEG_FIELDS.items():
        row[column] = beleg.get(name)
    verified = beleg.get("verified")
    if isinstance(verified, dict):
        for column, name in VERIFIED_FIELDS.items():
            row[column] = verified.get(name)
    return row


def statement_link_rows_from_record(record: dict) -> list[dict]:
    """The `statement_links` of one record, as rows, in the order it gave them.

    The order is the record's own: a derivation reads in an order, and the
    position column is what keeps it (schema.json, the owner).
    """
    out = []
    for position, link in enumerate(record.get("statement_links") or []):
        if not isinstance(link, dict):
            continue
        out.append(
            {
                "statement_id": record["id"],
                "position": position,
                "type": link.get("type"),
                "target_id": link.get("target"),
            }
        )
    return out


def statement_rows_sql(
    rows: list, belege: list, links: list, statement_links: list | None = None
) -> list[str]:
    """The inserts a new statement needs, in foreign-key order.

    `links` are the term links; `statement_links` are the links a statement
    carries onto other statements (schema.json), which only Ingest writes.
    """
    return (
        insert_statements("statements", STATEMENT_COLUMNS, rows)
        + insert_statements("belege", BELEG_COLUMNS, belege)
        + insert_statements("statement_terms", STATEMENT_TERM_COLUMNS, links)
        + insert_statements(
            "statement_links", STATEMENT_LINK_COLUMNS, statement_links or []
        )
    )


def wordings(root: Path, statement_id: str) -> list[dict]:
    """Every wording this statement has had, out of the store's own history.

    L6: "every earlier wording of a statement, and every earlier state of any
    row | the store's own history: each commit is a version of every row; the
    history of one row is a table to query".  No column keeps them — this is
    the query.  Consecutive commits that did not touch the sentence collapse
    into one entry, kept at the commit the wording first appeared in.
    """
    root = Path(root)
    if choose_backend(root) != "dolt":
        raise StoreError(
            "earlier wordings live in the store's history, and this store is still "
            "the phase-1 files; a corrected record keeps its previous sentence in "
            "text_original and earlier_wordings there."
        )
    rows = dolt_rows(
        root,
        "SELECT h.`text` AS `text`, h.`commit_hash` AS `commit_hash`, "
        "h.`commit_date` AS `commit_date`, l.`message` AS `message` "
        "FROM `dolt_history_statements` h "
        "JOIN `dolt_log` l ON l.`commit_hash` = h.`commit_hash` "
        f"WHERE h.`id` = {sql_literal(statement_id)} "
        "ORDER BY h.`commit_date`, h.`commit_hash`",
        ("text", "commit_hash", "commit_date", "message"),
    )
    out: list = []
    for row in rows:
        if out and out[-1]["text"] == row["text"]:
            continue
        out.append(row)
    return out


def beleg_from_row(row: dict) -> dict:
    """One Beleg row, back in the shape the record had it in."""
    beleg: dict = {}
    legacy = row.get("legacy_json") or {}
    for column, name in BELEG_FIELDS.items():
        value = row.get(column)
        if value is not None:
            beleg[name] = value
    verified = {
        name: row[column]
        for column, name in VERIFIED_FIELDS.items()
        if row.get(column) is not None
    }
    if row.get("verified_ts") is not None:
        rest = legacy.get("verified") or {}
        beleg["verified"] = {**verified, **rest} if isinstance(rest, dict) else verified
    for key, value in legacy.items():
        if key == "verified":
            continue
        beleg[key] = value
    return beleg


def statement_from_row(row: dict, belege: list, terms: list, links: list = ()) -> dict:
    """One statement row plus its Belege and terms, back in the record's shape.

    The keys ask and notes read — text, status, kind, belege, terms, note,
    status_note, origin, merge_candidate — come back under those names, so
    nothing above this module can tell which backend answered.  A column that
    is NULL leaves its key out, exactly as `record.get(...)` would find it.
    """
    legacy = row.get("legacy_json") or {}
    record: dict = {"id": row["id"]}
    for column, name in STATEMENT_FIELDS.items():
        value = row.get(column)
        if column == "no_support_found":
            value = as_bool(value)
        if value is not None:
            record[name] = value
    record["belege"] = belege
    if terms:
        record["terms"] = terms
    merge = {}
    if row.get("merge_target_id") is not None:
        merge["target_id"] = row["merge_target_id"]
    if row.get("merge_target_text") is not None:
        merge["target_text"] = row["merge_target_text"]
    rest = legacy.get("merge_candidate")
    if isinstance(rest, dict):
        merge.update(rest)
    if merge:
        record["merge_candidate"] = merge
    for key, value in legacy.items():
        if key == "merge_candidate":
            continue
        record[key] = value
    # The links table is the home of `statement_links` from 2026-09-10 on; an
    # imported record whose links had no table yet carries them in legacy_json,
    # and both are the same field of the same record, so both are shown.
    if links:
        record["statement_links"] = list(legacy.get("statement_links") or []) + list(links)
    return record


# What the database loader reads, one query per table: (table, query, the
# columns every row must carry).  One list, so the one-call path and its
# fallback in `read_store_tables` cannot ask different questions.
#
# `SELECT *` and not the column list for belege and statements: a database
# made before the table Beleg, or before `statement_author`, has no columns
# for them, and naming them would make a store unreadable until something
# wrote to it.  Reading is not an act (L4), so a read migrates nothing and
# asks for whatever the table has; the columns the door knows and the table
# lacks come back as None, which is what a passage Beleg carries there
# anyway, and "nobody recorded it" for the author.
STORE_QUERIES = (
    ("belege", "SELECT * FROM `belege` ORDER BY `statement_id`, `position`", BELEG_COLUMNS),
    (
        "statement_terms",
        "SELECT `statement_id`, `term_id` FROM `statement_terms` "
        "ORDER BY `statement_id`, `term_id`",
        STATEMENT_TERM_COLUMNS,
    ),
    (
        "statement_links",
        "SELECT `statement_id`, `position`, `type`, `target_id` FROM "
        "`statement_links` ORDER BY `statement_id`, `position`",
        STATEMENT_LINK_COLUMNS,
    ),
    ("statements", "SELECT * FROM `statements`", STATEMENT_COLUMNS),
    (
        "terms",
        "SELECT " + ", ".join(f"`{c}`" for c in TERM_COLUMNS) + " FROM `terms` ORDER BY `id`",
        TERM_COLUMNS,
    ),
    ("negative_findings", "SELECT `raw` FROM `negative_findings` ORDER BY `id`", ("raw",)),
    ("segmentations", segmentations_query(), SEGMENTATION_COLUMNS),
)

# Tables a database made before them does not have.  A read migrates nothing
# (L4), so a store without one of them reads as having none of its rows.
TABLES_ADDED_LATER = ("statement_links", "segmentations")


def read_store_tables(root: Path) -> dict:
    """table -> its rows, for every table in STORE_QUERIES, in one dolt call.

    One call when every table is there, which is the store as it stands.  A
    database older than one of TABLES_ADDED_LATER, or a segmentations table
    older than its columns, fails that call; then the catalogue is asked, as
    the loader always did, and the tables it lists are read in a second call.
    The segmentations are left out of that second call and out of the answer:
    door/presenter.py asks for them itself when it needs them, so a store
    that was readable before is readable now and fails where it failed before.
    """
    try:
        answers = dolt_result_sets(
            root, [query for _, query, _ in STORE_QUERIES], [c for _, _, c in STORE_QUERIES]
        )
        return {table: rows for (table, _, _), rows in zip(STORE_QUERIES, answers)}
    except StoreError:
        pass
    there = tables_in_information_schema(root)
    wanted = [
        item
        for item in STORE_QUERIES
        if item[0] != "segmentations"
        and (item[0] not in TABLES_ADDED_LATER or item[0] in there)
    ]
    answers = dolt_result_sets(
        root, [query for _, query, _ in wanted], [c for _, _, c in wanted]
    )
    found = {table: rows for (table, _, _), rows in zip(wanted, answers)}
    found.setdefault("statement_links", [])
    return found


def load_store_dolt(root: Path) -> Store:
    """The same Store, out of the database at `<root>/db`, read in one dolt call.

    Reading order inside a home file is not a fact the database keeps: a
    record's place in a file is bookkeeping, never state (L4 rule 5).  The
    statements come back ordered by home file and then by id, which is a
    deterministic order and the one the reads sort into anyway.
    """
    root = Path(root)
    if not root.is_dir():
        raise StoreError(f"no store at {root}")
    if not has_database(root):
        raise StoreError(f"no database at {database_dir(root)}")

    store = Store(root=root, statuses=load_statuses(root), backend="dolt")
    tables = read_store_tables(root)

    belege: dict = {}
    for row in tables["belege"]:
        belege.setdefault(row["statement_id"], []).append(beleg_from_row(row))
        store.beleg_positions.setdefault(row["statement_id"], []).append(row["position"])

    terms_of: dict = {}
    for row in tables["statement_terms"]:
        terms_of.setdefault(row["statement_id"], []).append(row["term_id"])

    # The links a statement carries onto other statements, in the order it
    # carries them.  A database made before the table existed simply has none.
    links_of: dict = {}
    for row in tables["statement_links"]:
        links_of.setdefault(row["statement_id"], []).append(
            {"type": row["type"], "target": row["target_id"]}
        )

    homes_seen = []
    for row in sorted(
        tables["statements"],
        key=lambda r: (home_sort_key(r.get("home_file") or ""), id_sort_key(r["id"])),
    ):
        home = row.get("home_file") or DB_DIR
        record = statement_from_row(
            row,
            belege.get(row["id"], []),
            terms_of.get(row["id"], []),
            links_of.get(row["id"], []),
        )
        store.statements.append(Statement(id=row["id"], home=home, record=record))
        store.by_id[row["id"]] = store.statements[-1]
        if home not in homes_seen:
            homes_seen.append(home)
    store.homes = homes_seen

    for row in tables["terms"]:
        store.terms[row["id"]] = {
            "id": row["id"],
            "label": row.get("label"),
            "label_alt": row.get("label_alt"),
            "home": row.get("source_file"),
        }

    for row in tables["negative_findings"]:
        finding = dict(row.get("raw") or {})
        finding["_home"] = "registry/negative_findings.jsonl"
        store.negative_findings.append(finding)
    store.negatives_by_statement = link_negative_findings(
        store.negative_findings, set(store.by_id)
    )
    store.segmentation_rows = tables.get("segmentations")
    return store


def load_rulings_dolt(root: Path) -> list[dict]:
    """The rulings out of the table, in sitting order and then Owner's order.

    `SELECT *` for the rulings, as the statements and the Belege are read: a
    database made before `grund` existed has no such column, and a read must
    not be what a store cannot survive.  The migration runs before the next
    act; until then the column reads as None, which is "no reason recorded".
    Both tables in one dolt call.
    """
    sittings, rulings = dolt_result_sets(
        root,
        [
            "SELECT `name`, `rulings_file` FROM `sittings`",
            "SELECT * FROM `rulings` ORDER BY `sitting`, `position`",
        ],
        [("name", "rulings_file"), RULING_COLUMNS],
    )
    files = {
        row["name"]: row.get("rulings_file") or f"checks/rulings_{row['name']}.jsonl"
        for row in sittings
    }
    out = []
    for row in rulings:
        out.append(
            {
                "id": row["statement_id"],
                "response": row.get("response"),
                "note": row.get("note"),
                "grund": row.get("grund"),
                "corrected_text": row.get("corrected_text"),
                "relevance_override": row.get("relevance_override"),
                "ts": row.get("ts"),
                "_run": row["sitting"],
                "_file": files.get(row["sitting"], f"checks/rulings_{row['sitting']}.jsonl"),
                "_position": row.get("position"),
                "_applied_at": row.get("applied_at"),
            }
        )
    return out


def load_store(root: Path, backend: str | None = None) -> Store:
    """The store, from the database when there is one and the files when not."""
    root = Path(root)
    if choose_backend(root, backend) == "dolt":
        return load_store_dolt(root)
    return load_store_files(root)


# --- writing (unused by ask and notes; here for the door's later commands) ---


def write_atomic(path: Path, text: str) -> None:
    """Write a file in one step: a temp file beside it, then os.replace.

    L4: no partial apply.  A half-written store file is the file-shaped
    version of that, so every write the door ever makes goes through here.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def dump_jsonl(rows: list) -> str:
    """JSON Lines text, UTF-8 wording kept as it is."""
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


# --- small shared helpers ---------------------------------------------------


def id_sort_key(record_id: str):
    """Sort ids so D-9 comes before D-100 and H1-2 before H1-10."""
    return tuple(
        int(part) if part.isdigit() else part for part in re.split(r"(\d+)", record_id or "")
    )


def home_sort_key(home: str):
    """The order candidate_home_files walks: statements.jsonl, then the inbox."""
    return (0, "") if home == "statements.jsonl" else (1, home or "")


def status_sort_key(status: str):
    """STATUS_ORDER first, anything unforeseen after it, alphabetically."""
    if status in STATUS_ORDER:
        return (0, STATUS_ORDER.index(status), "")
    return (1, 0, status)
