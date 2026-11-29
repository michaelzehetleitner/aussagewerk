#!/usr/bin/env python3
"""Referential integrity checker for the statement store.

Checks ONLY: JSON validity, id uniqueness, schema/vocabulary conformance,
reference resolution (components, terms, evidence sources), the
composition/evidence bookkeeping rules stated in schema.json, and the
evidence source paths of the inbox home files (the extraction-era stale set
is frozen and self-checking; anything newly dangling errors).

It performs NO content checks. It never blocks anything semantically;
content correctness is Owner's judgment (see docs/system-description/L3_truth_model.md).
Exit 0 = clean (warnings allowed), exit 1 = integrity errors.
"""
import json
import sys
from pathlib import Path

from door.profile import store_root

# The store root is an argument so a second store (stores/store_2/) needs no code
# change; default: $AUSSAGEWERK_STORE, else the profile's paths.aussagewerk_store
# (Contract F; door/profile.py).
STORE = (Path(sys.argv[1]) if len(sys.argv) > 1 else store_root()).resolve()
# Every path inside a store is relative to that store's root (ruling 2026-08-31),
# so evidence sources join onto STORE — the old repo-root anchor is gone.

errors: list[str] = []
warnings: list[str] = []


def load_jsonl(path: Path) -> list[dict]:
    records = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as e:
            errors.append(f"{path.name}:{i}: invalid JSON ({e})")
    return records


def main() -> int:
    schema = json.loads((STORE / "schema.json").read_text(encoding="utf-8"))
    svoc = schema["record_types"]["statement"]["vocab"]
    statements = load_jsonl(STORE / "statements.jsonl")
    terms = load_jsonl(STORE / "terms.jsonl")

    sids = [s.get("id") for s in statements]
    tids = [t.get("id") for t in terms]
    for name, ids in (("statements", sids), ("terms", tids)):
        dupes = {x for x in ids if ids.count(x) > 1 or not x}
        if dupes:
            errors.append(f"{name}: duplicate or missing ids: {sorted(map(str, dupes))}")
    sset, tset = set(sids), set(tids)

    def in_vocab(rec_id: str, field: str, value) -> None:
        allowed = svoc[field]["values"]
        if value not in allowed:
            errors.append(f"{rec_id}: {field}={value!r} not in vocabulary {allowed}")

    checked_sources: dict[tuple[str, str], bool] = {}

    def evidence_ok(rec_id: str, ref: dict) -> None:
        for req in ("evidence_id", "source", "work"):
            if not ref.get(req):
                errors.append(f"{rec_id}: evidence ref missing field {req!r}: {ref}")
                return
        key = (ref["source"], ref["evidence_id"])
        if key not in checked_sources:
            src = STORE / ref["source"]
            if not src.exists():
                checked_sources[key] = False
                errors.append(f"{rec_id}: evidence source not found: {ref['source']}")
                return
            checked_sources[key] = ref["evidence_id"] in src.read_text(encoding="utf-8", errors="replace")
        if not checked_sources[key]:
            errors.append(f"{rec_id}: evidence_id {ref['evidence_id']!r} not found in {ref['source']}")

    # --- statements ---
    import re
    for s in statements:
        rid = s.get("id", "<no id>")
        if not re.fullmatch(r"S-[1-9][0-9]*", rid):
            errors.append(f"{rid}: id must be numeric 'S-<n>' (semantics belong in fields, not ids)")
        if not (s.get("text") or "").strip():
            errors.append(f"{rid}: empty text")
        if s.get("text_lang") not in (None, "de", "en"):
            errors.append(f"{rid}: text_lang={s.get('text_lang')!r} not in (None, 'de', 'en')")
        for f in ("kind", "composition", "status"):
            in_vocab(rid, f, s.get(f))

        comp = s.get("components") or []
        if s.get("composition") == "compound":
            if not comp:
                errors.append(f"{rid}: compound without components")
            for c in comp:
                if c not in sset:
                    errors.append(f"{rid}: component {c!r} does not resolve")
                if c == rid:
                    errors.append(f"{rid}: statement is its own component")
        elif comp:
            errors.append(f"{rid}: atomic statement carries components {comp}")

        rel = s.get("relation")
        if rel is not None:
            if s.get("composition") != "atomic":
                errors.append(f"{rid}: relation on a non-atomic statement")
            else:
                in_vocab(rid, "relation_type", rel.get("relation_type"))
                in_vocab(rid, "sign", rel.get("sign"))
                for endpoint in ("subject_term", "object_term"):
                    if rel.get(endpoint) not in tset:
                        errors.append(f"{rid}: relation {endpoint} {rel.get(endpoint)!r} does not resolve")

        for link in s.get("statement_links") or []:
            if link.get("type") not in svoc["statement_link_type"]["values"]:
                errors.append(f"{rid}: statement_link type {link.get('type')!r} invalid")
            if link.get("target") not in sset:
                errors.append(f"{rid}: statement_link target {link.get('target')!r} does not resolve")
            if link.get("target") == rid:
                errors.append(f"{rid}: statement_link targets itself")

        belege = s.get("belege") or []
        # A derived statement carries no Beleg of its own and no open Beleg
        # search either: its evidence is the statements its derived_from links
        # name (schema.json, the owner).
        derived = [
            link
            for link in (s.get("statement_links") or [])
            if isinstance(link, dict) and link.get("type") == "derived_from"
        ]
        if (
            not belege
            and s.get("composition") != "compound"
            and not derived
            and not s.get("no_support_found")
        ):
            errors.append(
                f"{rid}: no belege, not compound, not derived, and no_support_found "
                "is not true"
            )
        for ref in belege:
            evidence_ok(rid, ref)

        for t in s.get("terms") or []:
            if t not in tset:
                errors.append(f"{rid}: term {t!r} does not resolve")
        for t in s.get("operationalises") or []:
            if t not in tset:
                errors.append(f"{rid}: operationalises target {t!r} does not resolve")

    # composition cycles (deep)
    graph = {s["id"]: (s.get("components") or []) for s in statements if s.get("id")}

    def cyclic(node: str, stack: set) -> bool:
        if node in stack:
            return True
        return any(cyclic(c, stack | {node}) for c in graph.get(node, []) if c in graph)

    for sid in graph:
        if cyclic(sid, set()):
            errors.append(f"{sid}: composition cycle")
            break

    # --- terms ---
    for t in terms:
        rid = t.get("id", "<no id>")
        if not re.fullmatch(r"T-[1-9][0-9]*", rid or ""):
            errors.append(f"{rid}: id must be numeric 'T-<n>'")
        if not (t.get("label") or "").strip():
            errors.append(f"{rid}: empty label")
        if t.get("definition_beleg"):
            evidence_ok(rid, t["definition_beleg"])
        for s_ref in t.get("statements") or []:
            if s_ref not in sset:
                errors.append(f"{rid}: statement ref {s_ref!r} does not resolve")

    # back-reference symmetry (warning only)
    for s in statements:
        for t in s.get("terms") or []:
            trec = next((x for x in terms if x.get("id") == t), None)
            if trec is not None and s["id"] not in (trec.get("statements") or []):
                warnings.append(f"{t}: missing back-reference to {s['id']}")

    # --- leads (optional file) ---
    leads_path = STORE / "leads.jsonl"
    if leads_path.exists():
        leads = load_jsonl(leads_path)
        lids = [l.get("id") for l in leads]
        if len(set(lids)) != len(lids):
            errors.append("leads: duplicate ids")
        for l in leads:
            rid = l.get("id", "<no id>")
            if not re.fullmatch(r"L-[1-9][0-9]*", rid or ""):
                errors.append(f"{rid}: lead id must be numeric 'L-<n>'")
            if l.get("status") not in schema["record_types"]["lead"]["vocab"]["status"]["values"]:
                errors.append(f"{rid}: lead status {l.get('status')!r} invalid")
            for ref in l.get("related") or []:
                if ref not in sset:
                    warnings.append(f"{rid}: related statement {ref!r} does not resolve")
        print(f"leads: {len(leads)}")

    # --- process notes (optional file) ---
    # Where an annotator note goes when it is not a fact about one record. Same
    # treatment as leads: ids, closed vocabularies, and references that resolve.
    pn_path = STORE / schema["record_types"]["process_note"]["file"]
    if pn_path.exists():
        pvoc = schema["record_types"]["process_note"]["vocab"]
        notes = load_jsonl(pn_path)
        pids = [n.get("id") for n in notes]
        if len(set(pids)) != len(pids):
            errors.append("process_notes: duplicate ids")
        staged = {r.get("id") for p in sorted((STORE / "inbox").glob("*.jsonl"))
                  for r in load_jsonl(p) if isinstance(r, dict)} if (STORE / "inbox").is_dir() else set()
        for n in notes:
            rid = n.get("id", "<no id>")
            if not re.fullmatch(r"P-[1-9][0-9]*", rid or ""):
                errors.append(f"{rid}: process note id must be numeric 'P-<n>'")
            if not (n.get("text") or "").strip():
                errors.append(f"{rid}: empty text")
            for field in ("kind", "status"):
                if n.get(field) not in pvoc[field]["values"]:
                    errors.append(f"{rid}: {field}={n.get(field)!r} not in vocabulary {pvoc[field]['values']}")
            if not (n.get("instances") or []):
                errors.append(f"{rid}: process note without instances")
            for ref in n.get("instances") or []:
                if ref not in sset and ref not in staged:
                    warnings.append(f"{rid}: instance {ref!r} resolves to neither a statement nor a staged record")
        print(f"process notes: {len(notes)}")

    # --- inbox evidence source paths ---
    # Public file stores have no inherited private source-path exceptions.
    KNOWN_STALE_SOURCES = {}

    def source_refs(node):
        if isinstance(node, dict):
            src = node.get("source")
            if isinstance(src, str) and src:
                yield src
            for value in node.values():
                yield from source_refs(value)
        elif isinstance(node, list):
            for value in node:
                yield from source_refs(value)

    inbox_dir = STORE / "inbox"
    n_refs = n_known = 0
    if inbox_dir.is_dir():
        for path in sorted(inbox_dir.glob("*.jsonl")):
            if path.name.startswith("_"):
                continue  # derived draw pools, not homes
            for number, record in enumerate(load_jsonl(path), 1):
                for src in source_refs(record):
                    clean = src.lstrip("./")
                    n_refs += 1
                    if (STORE / clean).exists():
                        continue
                    if clean in KNOWN_STALE_SOURCES:
                        n_known += 1
                        if not (STORE / KNOWN_STALE_SOURCES[clean]).exists():
                            errors.append(
                                f"{path.name}: known stale source {clean!r} lost "
                                f"its living target {KNOWN_STALE_SOURCES[clean]!r}"
                            )
                    else:
                        errors.append(
                            f"{path.name} record {number}: NEW dangling evidence "
                            f"source {clean!r}"
                        )
        print(f"inbox evidence sources: {n_refs} refs, {n_known} known-stale "
              f"(extraction era, living targets verified)")

    n_prop = sum(1 for s in statements if s.get("status") == "proposed")
    n_open = sum(1 for s in statements if s.get("no_support_found"))
    print(f"statements: {len(statements)} ({n_prop} proposed, {n_open} without support / search open)")
    print(f"terms: {len(terms)}")
    for w in warnings:
        print(f"WARNING: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    print("integrity: " + ("FAIL" if errors else "OK"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
