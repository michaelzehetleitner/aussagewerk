"""Draft segmentations: validated, mutable analyses of one exact wording.

This is the deliberately small first trial.  The database knows the future
approval ladder, but this command can write only ``draft``.  Create, update
and rebase are named door acts; show and list are reads.  No search is
coupled to segmentations.  The read verbs (ask, statement show, derivation)
show a statement's best segmentation, marked with its approval state, through
door/presenter.py; they read it and never change it.

``show`` adds ``resolved_terms`` beside the stored row: each term occurrence
with its term_id resolved to the term's label and label_alt.  A term is
resolved only through a stored term_id, never by matching words.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import store as store_module
from .store import StoreError


HELP = "create, change and read validated draft segmentations"
SCHEMA_VERSION = 1
APPROVAL_STATE = "draft"
ID_PATTERN = re.compile(r"^SEG-([1-9][0-9]*)$")
# Who stands at the door: an agent or the owner (person.owner_token).
def by_values() -> tuple:
    return ("agent", store_module.owner_token())
COVERAGE_VALUES = {"unstarted", "partial", "complete"}
COVERAGE_KEYS = (
    "substatements",
    "term_occurrences",
    "relations",
    "scalar_readings",
)
RELATION_TYPES = {
    "is_influenced_by",
    "correlates_with",
    "type_of",
    "part_of",
    "manifestation_of",
    "operationalises",
}
ROLES = {
    "influencer",
    "affected",
    "associate",
    "instance",
    "type",
    "part",
    "whole",
    "manifestation",
    "construct",
    "indicator",
    "agent",
    "patient",
    "experiencer",
    "attitude_holder",
    "attitude_content",
    "attitude_object",
    "member",
    "group",
    "allocator",
    "resource",
    "recipient",
    "beneficiary",
    "comparand",
    "comparison_reference",
    "comparison_dimension",
}
CONDITION_KINDS = {"antecedent", "population", "context", "temporal"}
FUNCTIONAL_FORMS = {
    "unspecified",
    "stated_linear",
    "stated_monotonic",
    "stated_threshold",
    "stated_saturating",
}


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def statement_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def exact_keys(value: dict, required: set[str], optional: set[str], where: str) -> None:
    missing = sorted(required - set(value))
    extra = sorted(set(value) - required - optional)
    if missing:
        raise StoreError(f"{where}: missing " + ", ".join(missing))
    if extra:
        raise StoreError(f"{where}: unknown " + ", ".join(extra))


def nonempty_string(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{where}: must be non-empty text")
    return value


def string_list(value, where: str, empty: bool = True) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise StoreError(f"{where}: must be a list of non-empty ids")
    if not empty and not value:
        raise StoreError(f"{where}: must not be empty")
    if len(value) != len(set(value)):
        raise StoreError(f"{where}: contains an id twice")
    return value


def spans(value, statement_text: str, where: str, empty: bool = False) -> list[dict]:
    if not isinstance(value, list) or (not empty and not value):
        raise StoreError(f"{where}: must be a non-empty list of spans")
    out = []
    for position, span in enumerate(value, 1):
        spot = f"{where}[{position}]"
        if not isinstance(span, dict):
            raise StoreError(f"{spot}: must be an object")
        exact_keys(span, {"start", "end", "text"}, set(), spot)
        start, end, text = span["start"], span["end"], span["text"]
        if type(start) is not int or type(end) is not int or start < 0 or end <= start:
            raise StoreError(f"{spot}: start/end must describe a non-empty half-open span")
        if end > len(statement_text):
            raise StoreError(f"{spot}: end {end} lies beyond the statement ({len(statement_text)})")
        if not isinstance(text, str) or statement_text[start:end] != text:
            raise StoreError(f"{spot}: text is not exactly statement[{start}:{end}]")
        out.append(span)
    if any(right["start"] < left["start"] for left, right in zip(out, out[1:])):
        raise StoreError(f"{where}: spans must be ordered by start")
    return out


def validate_payload(payload, statement_text: str, schema_version: int = SCHEMA_VERSION) -> dict:
    """Validate segmentation/v1 and return it unchanged.

    This intentionally validates structure, vocabularies, exact source spans,
    coverage and all local references.  It does not infer or normalise content.
    """
    if schema_version != SCHEMA_VERSION:
        raise StoreError(f"unsupported segmentation schema_version {schema_version}; known: 1")
    if not isinstance(payload, dict):
        raise StoreError("payload: must be an object")
    exact_keys(payload, set(COVERAGE_KEYS) | {"coverage"}, set(), "payload")
    coverage = payload["coverage"]
    if not isinstance(coverage, dict):
        raise StoreError("payload.coverage: must be an object")
    exact_keys(coverage, set(COVERAGE_KEYS), set(), "payload.coverage")
    for key in COVERAGE_KEYS:
        if coverage[key] not in COVERAGE_VALUES:
            raise StoreError(
                f"payload.coverage.{key}: must be unstarted, partial or complete"
            )
        if not isinstance(payload[key], list):
            raise StoreError(f"payload.{key}: must be a list")
        if coverage[key] == "unstarted" and payload[key]:
            raise StoreError(f"payload.{key}: must be empty while coverage is unstarted")

    ids: dict[str, str] = {}
    references: list[tuple[str, str, set[str]]] = []

    def add_id(raw, kind: str, where: str) -> str:
        item_id = nonempty_string(raw, where)
        if item_id in ids:
            raise StoreError(f"{where}: {item_id!r} already names {ids[item_id]}")
        ids[item_id] = kind
        return item_id

    def reference(raw, where: str, kinds: set[str]) -> None:
        references.append((nonempty_string(raw, where), where, kinds))

    for position, item in enumerate(payload["substatements"], 1):
        where = f"payload.substatements[{position}]"
        if not isinstance(item, dict):
            raise StoreError(f"{where}: must be an object")
        exact_keys(item, {"id", "text", "text_kind", "spans"}, {"logic"}, where)
        add_id(item["id"], "substatement", where + ".id")
        text = nonempty_string(item["text"], where + ".text")
        if item["text_kind"] not in ("verbatim", "reconstructed"):
            raise StoreError(f"{where}.text_kind: must be verbatim or reconstructed")
        anchors = spans(item["spans"], statement_text, where + ".spans")
        if item["text_kind"] == "verbatim" and text != "".join(s["text"] for s in anchors):
            raise StoreError(f"{where}.text: verbatim text must equal its span text(s) in order")
        logic = item.get("logic")
        if logic is not None:
            if not isinstance(logic, dict):
                raise StoreError(f"{where}.logic: must be an object")
            exact_keys(logic, set(), {"polarity", "modality", "conditions"}, where + ".logic")
            if "polarity" in logic and logic["polarity"] not in ("affirmed", "negated"):
                raise StoreError(f"{where}.logic.polarity: must be affirmed or negated")
            if "modality" in logic and logic["modality"] not in (
                "asserted", "possible", "necessary"
            ):
                raise StoreError(
                    f"{where}.logic.modality: must be asserted, possible or necessary"
                )
            conditions = logic.get("conditions", [])
            if not isinstance(conditions, list):
                raise StoreError(f"{where}.logic.conditions: must be a list")
            for number, condition in enumerate(conditions, 1):
                cwhere = f"{where}.logic.conditions[{number}]"
                if not isinstance(condition, dict):
                    raise StoreError(f"{cwhere}: must be an object")
                exact_keys(condition, {"id", "kind", "ref", "scope_ref"}, set(), cwhere)
                add_id(condition["id"], "condition", cwhere + ".id")
                if condition["kind"] not in CONDITION_KINDS:
                    raise StoreError(f"{cwhere}.kind: unknown condition kind {condition['kind']!r}")
                reference(condition["ref"], cwhere + ".ref", {"substatement", "term_occurrence", "relation"})
                reference(
                    condition["scope_ref"],
                    cwhere + ".scope_ref",
                    {"substatement", "relation", "scalar_reading"},
                )

    for position, item in enumerate(payload["term_occurrences"], 1):
        where = f"payload.term_occurrences[{position}]"
        if not isinstance(item, dict):
            raise StoreError(f"{where}: must be an object")
        exact_keys(item, {"id", "label", "spans", "substatement_ids"}, {"term_id"}, where)
        add_id(item["id"], "term_occurrence", where + ".id")
        label = nonempty_string(item["label"], where + ".label")
        anchors = spans(item["spans"], statement_text, where + ".spans")
        if label != "".join(s["text"] for s in anchors):
            raise StoreError(f"{where}.label: must equal its span text(s) in order")
        if "term_id" in item and item["term_id"] is not None:
            nonempty_string(item["term_id"], where + ".term_id")
        for target in string_list(item["substatement_ids"], where + ".substatement_ids", False):
            reference(target, where + ".substatement_ids", {"substatement"})

    for position, item in enumerate(payload["relations"], 1):
        where = f"payload.relations[{position}]"
        if not isinstance(item, dict):
            raise StoreError(f"{where}: must be an object")
        exact_keys(
            item,
            {"id", "relation_type", "predicate_spans", "arguments", "substatement_ids"},
            set(),
            where,
        )
        add_id(item["id"], "relation", where + ".id")
        if item["relation_type"] not in RELATION_TYPES:
            raise StoreError(f"{where}.relation_type: unknown value {item['relation_type']!r}")
        spans(item["predicate_spans"], statement_text, where + ".predicate_spans")
        arguments = item["arguments"]
        if not isinstance(arguments, list) or len(arguments) < 2:
            raise StoreError(f"{where}.arguments: must contain at least two arguments")
        for number, argument in enumerate(arguments, 1):
            awhere = f"{where}.arguments[{number}]"
            if not isinstance(argument, dict):
                raise StoreError(f"{awhere}: must be an object")
            exact_keys(argument, {"role", "ref"}, set(), awhere)
            if argument["role"] not in ROLES:
                raise StoreError(f"{awhere}.role: unknown role {argument['role']!r}")
            reference(
                argument["ref"], awhere + ".ref", {"substatement", "term_occurrence", "relation"}
            )
        for target in string_list(item["substatement_ids"], where + ".substatement_ids", False):
            reference(target, where + ".substatement_ids", {"substatement"})

    for position, item in enumerate(payload["scalar_readings"], 1):
        where = f"payload.scalar_readings[{position}]"
        if not isinstance(item, dict):
            raise StoreError(f"{where}: must be an object")
        kind = item.get("kind")
        if kind == "directional_association":
            exact_keys(
                item,
                {"id", "kind", "relation_ref", "predictor", "outcome", "functional_form"},
                set(),
                where,
            )
            add_id(item["id"], "scalar_reading", where + ".id")
            reference(item["relation_ref"], where + ".relation_ref", {"relation"})
            for name in ("predictor", "outcome"):
                endpoint = item[name]
                ewhere = f"{where}.{name}"
                if not isinstance(endpoint, dict):
                    raise StoreError(f"{ewhere}: must be an object")
                exact_keys(endpoint, {"ref", "direction"}, set(), ewhere)
                if endpoint["direction"] not in ("higher", "lower"):
                    raise StoreError(f"{ewhere}.direction: must be higher or lower")
                reference(endpoint["ref"], ewhere + ".ref", {"substatement", "term_occurrence"})
            if item["functional_form"] not in FUNCTIONAL_FORMS:
                raise StoreError(f"{where}.functional_form: unknown value")
        elif kind == "temporal_change":
            exact_keys(item, {"id", "kind", "variable", "scope_ref"}, set(), where)
            add_id(item["id"], "scalar_reading", where + ".id")
            variable = item["variable"]
            if not isinstance(variable, dict):
                raise StoreError(f"{where}.variable: must be an object")
            exact_keys(variable, {"ref", "direction"}, set(), where + ".variable")
            if variable["direction"] not in ("increase", "decrease", "stable"):
                raise StoreError(f"{where}.variable.direction: must be increase, decrease or stable")
            reference(variable["ref"], where + ".variable.ref", {"substatement", "term_occurrence"})
            reference(
                item["scope_ref"], where + ".scope_ref", {"substatement", "relation", "condition"}
            )
        else:
            raise StoreError(f"{where}.kind: must be directional_association or temporal_change")

    for target, where, kinds in references:
        actual = ids.get(target)
        if actual is None:
            raise StoreError(f"{where}: {target!r} is not defined in this payload")
        if actual not in kinds:
            raise StoreError(f"{where}: {target!r} names {actual}, expected " + " or ".join(sorted(kinds)))
    return payload


def empty_payload() -> dict:
    return {
        "coverage": {key: "unstarted" for key in COVERAGE_KEYS},
        **{key: [] for key in COVERAGE_KEYS},
    }


def read_payload(path: Path | None) -> dict:
    if path is None:
        return empty_payload()
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise StoreError(f"cannot read segmentation payload {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise StoreError(f"{path}: invalid JSON ({error})") from error


def table_exists(root: Path) -> bool:
    return (
        store_module.choose_backend(root) == "dolt"
        and "segmentations" in store_module.tables_in_information_schema(root)
    )


def rows(root: Path, where: str = "", order: str = "`id`") -> list[dict]:
    if not table_exists(root):
        return []
    return store_module.dolt_rows(
        root,
        store_module.segmentations_query(where, order),
        store_module.SEGMENTATION_COLUMNS,
    )


def one(root: Path, segmentation_id: str) -> dict:
    found = rows(root, "`id` = " + store_module.sql_literal(segmentation_id))
    if not found:
        raise StoreError(f"no segmentation {segmentation_id!r} in this store")
    return found[0]


def statement(root: Path, statement_id: str):
    loaded = store_module.load_store(root)
    found = loaded.by_id.get(statement_id)
    if found is None:
        raise StoreError(f"no statement {statement_id!r} in this store")
    return found


def next_id(root: Path) -> str:
    top = 0
    for row in rows(root):
        match = ID_PATTERN.fullmatch(row["id"] or "")
        if match:
            top = max(top, int(match.group(1)))
    return f"SEG-{top + 1}"


def stale(row: dict, statement_text: str) -> bool:
    return row["statement_text_hash"] != statement_hash(statement_text)


def public(row: dict, statement_text: str) -> dict:
    return {**row, "stale": stale(row, statement_text)}


def render(row: dict) -> str:
    marker = "STALE" if row["stale"] else "current wording"
    return (
        f"{row['id']} · {row['approval_state']} · statement {row['statement_id']} · "
        f"segmentation/v{row['schema_version']} · {marker}\n"
        + json.dumps(row["payload"], ensure_ascii=False, indent=2)
    )


def resolved_terms(row: dict, terms: dict) -> list[dict]:
    """The term occurrences of one segmentation row, their term ids resolved.

    `surface` is the occurrence's own `label`, the words as they stand in the
    sentence; `label` and `label_alt` belong to the term record its term_id
    names.  No term_id, or one no term record has, stays unresolved: nothing
    here matches a surface against a label.  Every item carries the row's
    approval state, so a draft's terms never read as checked ones.
    """
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    out = []
    for occurrence in payload.get("term_occurrences") or []:
        if not isinstance(occurrence, dict):
            continue
        term_id = occurrence.get("term_id")
        term = terms.get(term_id) if isinstance(term_id, str) else None
        out.append(
            {
                "occurrence_id": occurrence.get("id"),
                "surface": occurrence.get("label"),
                "spans": occurrence.get("spans") or [],
                "substatement_ids": occurrence.get("substatement_ids") or [],
                "term_id": term_id,
                "label": term.get("label") if term else None,
                "label_alt": term.get("label_alt") if term else None,
                "resolved": term is not None,
                "segmentation_id": row.get("id"),
                "approval_state": row.get("approval_state"),
            }
        )
    return out


def spans_text(found: list) -> str:
    return ", ".join(
        f"{item.get('start')}–{item.get('end')}" for item in found if isinstance(item, dict)
    )


def term_words(item: dict) -> str:
    """A resolved term's labels, or why there are none."""
    if item["term_id"] is None:
        return "no term id"
    if not item["resolved"]:
        return f"term {item['term_id']} (no term record)"
    labels = " / ".join(label for label in (item["label"], item["label_alt"]) if label)
    return f"term {item['term_id']} {labels}".rstrip()


def render_resolved_terms(items: list[dict], prefix: str) -> list[str]:
    return [
        f"{prefix}{item['occurrence_id']} «{item['surface']}» "
        f"[{spans_text(item['spans'])}] · in {', '.join(item['substatement_ids'])} · "
        + term_words(item)
        for item in items
    ]


def create(args) -> int:
    root = Path(args.store)
    item = statement(root, args.statement_id)
    payload = validate_payload(read_payload(args.payload), item.text, args.schema_version)
    existing = rows(
        root,
        "`statement_id` = " + store_module.sql_literal(item.id)
        + " AND `schema_version` = " + str(args.schema_version)
        + " AND `approval_state` = 'draft'",
    )
    if existing:
        suffix = "; it is stale, use rebase" if stale(existing[0], item.text) else "; use update"
        raise StoreError(
            f"statement {item.id} already has draft {existing[0]['id']} for "
            f"segmentation/v{args.schema_version}{suffix}"
        )
    when = stamp()
    row = {
        "id": next_id(root),
        "statement_id": item.id,
        "approval_state": APPROVAL_STATE,
        "schema_version": args.schema_version,
        "payload": payload,
        "statement_text_hash": statement_hash(item.text),
        "created_by": args.by,
        "created_at": when,
        "updated_by": args.by,
        "updated_at": when,
        "origin": args.origin,
    }
    if args.write:
        store_module.ensure_segmentation_table(root)
        sql = "\n".join(
            store_module.insert_statements("segmentations", store_module.SEGMENTATION_COLUMNS, [row])
        )
        store_module.dolt_act(root, sql, f"segmentation draft create: {row['id']} for {item.id}")
    answer = public(row, item.text)
    print(json.dumps(answer, ensure_ascii=False, indent=2) if args.json else render(answer))
    if not args.write:
        print("dry run · pass --write to create")
    return 0


def update(args) -> int:
    root = Path(args.store)
    before = one(root, args.id)
    if before["approval_state"] != APPROVAL_STATE:
        raise StoreError(f"{args.id}: only a draft can be changed")
    item = statement(root, before["statement_id"])
    if stale(before, item.text):
        raise StoreError(f"{args.id}: stale against statement {item.id}; use rebase, not update")
    payload = validate_payload(read_payload(args.payload), item.text, before["schema_version"])
    when = stamp()
    changes = {"payload": payload, "updated_by": args.by, "updated_at": when}
    after = {**before, **changes}
    if args.write:
        store_module.dolt_act(
            root,
            store_module.update_sql("segmentations", changes, {"id": args.id}),
            f"segmentation draft update: {args.id} for {item.id}",
        )
    answer = public(after, item.text)
    print(json.dumps(answer, ensure_ascii=False, indent=2) if args.json else render(answer))
    if not args.write:
        print("dry run · pass --write to update")
    return 0


def rebase(args) -> int:
    root = Path(args.store)
    before = one(root, args.id)
    if before["approval_state"] != APPROVAL_STATE:
        raise StoreError(f"{args.id}: only a draft can be rebased")
    item = statement(root, before["statement_id"])
    if not stale(before, item.text):
        raise StoreError(f"{args.id}: is not stale; use update")
    payload = validate_payload(read_payload(args.payload), item.text, before["schema_version"])
    when = stamp()
    old_hash = before["statement_text_hash"]
    new_hash = statement_hash(item.text)
    changes = {
        "payload": payload,
        "statement_text_hash": new_hash,
        "updated_by": args.by,
        "updated_at": when,
    }
    after = {**before, **changes}
    if args.write:
        store_module.dolt_act(
            root,
            store_module.update_sql("segmentations", changes, {"id": args.id}),
            f"segmentation draft rebase: {args.id} for {item.id} · {old_hash[:12]} → {new_hash[:12]}",
        )
    answer = public(after, item.text)
    print(json.dumps(answer, ensure_ascii=False, indent=2) if args.json else render(answer))
    if not args.write:
        print(f"dry run · rebase {old_hash[:12]} → {new_hash[:12]} · pass --write to rebase")
    return 0


def show(args) -> int:
    root = Path(args.store)
    row = one(root, args.id)
    loaded = store_module.load_store(root)
    item = loaded.by_id.get(row["statement_id"])
    if item is None:
        raise StoreError(f"no statement {row['statement_id']!r} in this store")
    answer = public(row, item.text)
    answer["resolved_terms"] = resolved_terms(row, loaded.terms)
    if args.json:
        print(json.dumps(answer, ensure_ascii=False, indent=2))
        return 0
    print(render(answer))
    if answer["resolved_terms"]:
        print("resolved terms:")
        for line in render_resolved_terms(answer["resolved_terms"], "  "):
            print(line)
    return 0


def list_rows(args) -> int:
    root = Path(args.store)
    filters = []
    if args.statement:
        filters.append("`statement_id` = " + store_module.sql_literal(args.statement))
    if args.schema_version is not None:
        filters.append("`schema_version` = " + str(args.schema_version))
    found = rows(root, " AND ".join(filters), "`statement_id`, `schema_version`, `id`")
    loaded = store_module.load_store(root)
    answer = [
        public(row, loaded.by_id[row["statement_id"]].text)
        for row in found
        if row["statement_id"] in loaded.by_id
    ]
    if args.json:
        print(json.dumps(answer, ensure_ascii=False, indent=2))
    elif not answer:
        print("no segmentations")
    else:
        for row in answer:
            marker = "STALE" if row["stale"] else "current"
            print(
                f"{row['id']} · {row['approval_state']} · {row['statement_id']} · "
                f"segmentation/v{row['schema_version']} · {marker}"
            )
    return 0


def add_common_write(parser) -> None:
    parser.add_argument("--by", choices=by_values(), required=True, help="who stands at the door")
    parser.add_argument("--write", action="store_true", help="write after the dry run")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def register(subparsers) -> None:
    parser = subparsers.add_parser("segmentations", help=HELP)
    actions = parser.add_subparsers(dest="segmentation_action", required=True)

    create_parser = actions.add_parser("create", help="create one validated draft")
    create_parser.add_argument("statement_id")
    create_parser.add_argument("payload", type=Path)
    create_parser.add_argument("--schema-version", type=int, default=SCHEMA_VERSION)
    create_parser.add_argument("--origin")
    add_common_write(create_parser)
    create_parser.set_defaults(handler=create)

    update_parser = actions.add_parser("update", help="change a current-wording draft")
    update_parser.add_argument("id")
    update_parser.add_argument("payload", type=Path)
    add_common_write(update_parser)
    update_parser.set_defaults(handler=update)

    rebase_parser = actions.add_parser("rebase", help="start the stale draft on new wording")
    rebase_parser.add_argument("id")
    rebase_parser.add_argument("payload", type=Path, nargs="?")
    add_common_write(rebase_parser)
    rebase_parser.set_defaults(handler=rebase)

    show_parser = actions.add_parser("show", help="show one draft and whether it is stale")
    show_parser.add_argument("id")
    show_parser.add_argument("--json", action="store_true")
    show_parser.set_defaults(handler=show)

    list_parser = actions.add_parser("list", help="list drafts")
    list_parser.add_argument("--statement")
    list_parser.add_argument("--schema-version", type=int)
    list_parser.add_argument("--json", action="store_true")
    list_parser.set_defaults(handler=list_rows)
