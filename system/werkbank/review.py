"""Projection of a list's selected entries for the final review, the Kontrollblick.

Use the same selection function as ingestion, each draft in its latest
Fassung. Filtering evidence affects only this view, never the saved
selection or the eventual entry; the view's one button, Eintragen, stands
only with the whole selection (werkbank/list_entry.py).
"""

from __future__ import annotations

from copy import deepcopy

from door import lists
from door.store import StoreError


def select_review_rows(view: dict) -> list[tuple[str, dict]]:
    if view["problems"]:
        raise StoreError("; ".join(view["problems"]))
    changes = view["changes"]
    inactive = set(changes["replaced"]) | set(changes["closed"])
    active = [(line, record) for line, record in view["rows"] if record["label"] not in inactive]
    rows, _, pairs = lists.rows_for_entry(
        active, view["answers"], view["entered"], view["path"].name, view.get("wordings")
    )
    labels = {line: label for label, line in pairs}
    return [(labels[line], deepcopy(record)) for line, record in rows]


def build_review_entries(rows: list, statements: dict, *, attested_only: bool = True) -> list:
    entries = []
    for label, record in rows:
        shown, excluded = [], []
        for kind, ids in (
            ("Aussagenbeleg", record.get("supports") or []),
            ("Prämisse", record.get("derived_from") or []),
        ):
            for sid in ids:
                node = statements.get(sid)
                item = {"id": sid, "kind": kind, **(node or {"status": "unavailable"})}
                if node is None or (attested_only and node["status"] != "attested"):
                    excluded.append(item)
                else:
                    shown.append(item)
        entries.append({
            "label": label,
            "text": record["text"],
            "belege": record.get("belege") or [],
            "statements": shown,
            "excluded": excluded,
        })
    return entries
