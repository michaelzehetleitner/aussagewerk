"""Append-preserving waiting-list changes, guarded against newer human work.

The note keeps every draft, including replacements and closed drafts. Its one
metadata comment only records which drafts left the active list; it grants no
approval and never writes a statement. Source checks cover added records only.
The guard counts the list's revision, answers, entries and Fassungen (L6, "A
list revised after discussion"): a newer one of any refuses the update.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from pathlib import Path
from urllib.parse import quote

from . import ingest, lists
from .store import StoreError
from .waiting_storage import check_room_paths, lock_waiting_room
from .waiting_submission import (
    _json_line,
    _problem,
    _result,
    check_waiting_list,
    default_werkbank_url,
    normalise_name,
)

_MARKER = "<!-- waiting-list-state"
_COMMENT = re.compile(r"<!-- waiting-list-state (\{.*\}) -->\Z")
_STATE_KEYS = {"revision", "answers", "entered", "wordings"}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate metadata key {key!r}")
        result[key] = value
    return result


def _read_note(path: Path) -> dict:
    """Read a single note snapshot, retaining its exact line endings and bytes."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise StoreError("the waiting list must be an existing regular note")
    text = path.read_bytes().decode("utf-8")
    blocks, opens = ingest.jsonl_blocks(text)
    if len(blocks) != 1:
        raise StoreError("a waiting list must contain exactly one jsonl block")
    rows = []
    for number, line in blocks[0]:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as error:
            raise StoreError(f"line {number}: invalid draft JSON: {error}") from error
        if not isinstance(record, dict) or not isinstance(record.get("label"), str):
            raise StoreError(f"line {number}: a waiting draft needs a label")
        if not lists.LABEL.fullmatch(record["label"]):
            raise StoreError(f"line {number}: invalid waiting draft label")
        rows.append((number, record))
    if not rows:
        raise StoreError("a waiting list must contain at least one draft")
    problems = lists.check_labels(rows)
    if problems:
        raise StoreError("; ".join(problems))
    lines = text.splitlines(keepends=True)
    # opens is one-based; the body ends immediately before the closing fence.
    closing = opens[0] + len(blocks[0])
    labels = {record["label"] for _, record in rows}
    entered = lists.entered_labels(path)
    if set(entered) - labels:
        raise StoreError("entered footer references an unknown waiting draft")
    changes, metadata_line = _parse_changes(lines, closing, labels, entered)
    return {
        "text": text,
        "lines": lines,
        "closing": closing,
        "rows": rows,
        "labels": labels,
        "entered": entered,
        "changes": changes,
        "metadata_line": metadata_line,
    }


def _parse_changes(lines, closing, labels, entered):
    candidates = [
        number for number, line in enumerate(lines) if line.lstrip().startswith(_MARKER)
    ]
    if not candidates:
        return {"revision": 0, "replaced": {}, "closed": {}}, None
    if len(candidates) != 1:
        raise StoreError(
            "a waiting list may contain only one waiting-list-state comment"
        )
    number = candidates[0]
    match = _COMMENT.fullmatch(lines[number].rstrip("\r\n"))
    if number <= closing or not match:
        raise StoreError("waiting-list-state must be one strict comment after jsonl")
    try:
        changes = json.loads(match.group(1), object_pairs_hook=_unique_object)
    except ValueError as error:
        raise StoreError(f"invalid waiting-list-state JSON: {error}") from error
    if not isinstance(changes, dict) or set(changes) != {
        "revision",
        "replaced",
        "closed",
    }:
        raise StoreError("waiting-list-state needs only revision, replaced and closed")
    revision = changes["revision"]
    if type(revision) is not int or revision < 0:
        raise StoreError("waiting-list-state revision must be a nonnegative integer")
    replaced, closed = changes["replaced"], changes["closed"]
    if not isinstance(replaced, dict) or not isinstance(closed, dict):
        raise StoreError("waiting-list-state replaced and closed must be objects")
    if set(replaced) & set(closed):
        raise StoreError("a draft cannot be both replaced and closed")
    if (set(replaced) | set(closed)) - labels:
        raise StoreError("waiting-list-state references an unknown draft")
    if (set(replaced) | set(closed)) & set(entered):
        raise StoreError("an entered draft cannot be replaced or closed")
    if any(
        not isinstance(value, str) or value not in labels for value in replaced.values()
    ):
        raise StoreError("every replacement must name an existing draft")
    if len(set(replaced.values())) != len(replaced):
        raise StoreError("each replacement needs its own new draft")
    if any(
        not isinstance(reason, str) or not reason.strip() for reason in closed.values()
    ):
        raise StoreError("every closed draft needs a nonempty reason")
    if revision == 0 and (replaced or closed):
        raise StoreError("waiting-list-state changes require a positive revision")
    for label in replaced:
        seen = set()
        while label in replaced:
            if label in seen:
                raise StoreError("waiting-list-state replacements contain a cycle")
            seen.add(label)
            label = replaced[label]
    return changes, number


def read_list_changes(path) -> dict:
    """Read revision/inactive labels, refusing malformed metadata or references."""
    try:
        return _read_note(Path(path))["changes"]
    except (OSError, UnicodeError) as error:
        raise StoreError(f"cannot read waiting-list changes: {error}") from error


def _read_state(path: Path, note: dict) -> dict:
    answers = lists.answers_path(path)
    if answers.is_symlink() or (answers.exists() and not answers.is_file()):
        raise StoreError("the current answers must be a regular file")
    count = 0
    if answers.exists():
        # Count physical rows, including invalid ones: any newer human write
        # makes the editor's expected state stale, not only a valid answer.
        count = sum(bool(line.strip()) for line in answers.read_bytes().split(b"\n"))
    from .waiting_wordings import count_lines, wordings_path

    wordings = wordings_path(path)
    if wordings.is_symlink() or (wordings.exists() and not wordings.is_file()):
        raise StoreError("the Fassungen file must be a regular file")
    return {
        "revision": note["changes"]["revision"],
        "answers": count,
        "entered": len(note["entered"]),
        "wordings": count_lines(wordings),
    }


def read_list_state(path) -> dict:
    """Read the edit guard without creating locks, caches or other files."""
    try:
        path = Path(path)
        return _read_state(path, _read_note(path))
    except (OSError, UnicodeError) as error:
        raise StoreError(f"cannot read waiting-list state: {error}") from error


def _check_request(payload, result):
    if not isinstance(payload, dict):
        _problem(result, "a revision request must be one JSON object")
        return False
    unknown = set(payload) - {"name", "expected_state", "add", "replace", "close"}
    if unknown:
        _problem(result, "unknown revision keys: " + ", ".join(map(str, unknown)))
    try:
        result["name"] = normalise_name(payload.get("name"))
    except StoreError as error:
        _problem(result, str(error))
    expected = payload.get("expected_state")
    if (
        not isinstance(expected, dict)
        or set(expected) != _STATE_KEYS
        or any(type(value) is not int or value < 0 for value in expected.values())
    ):
        _problem(
            result,
            "expected_state needs nonnegative integer revision, answers, entered and "
            "wordings (copy current_state from waiting status)",
        )
    for key in ("add", "replace", "close"):
        if key in payload and not isinstance(payload[key], list):
            _problem(result, f"{key} must be a list")
    if result["problems"]:
        return False
    if not any(payload.get(key) for key in ("add", "replace", "close")):
        _problem(
            result, "a revision needs at least one add, replace or close operation"
        )
    for key, fields in (
        ("replace", {"label", "record"}),
        ("close", {"label", "reason"}),
    ):
        for position, item in enumerate(payload.get(key, []), 1):
            if not isinstance(item, dict) or set(item) != fields:
                _problem(
                    result,
                    f"{key} {position}: expected only {', '.join(sorted(fields))}",
                )
                continue
            if not isinstance(item["label"], str) or not lists.LABEL.fullmatch(
                item["label"]
            ):
                _problem(result, f"{key} {position}: label must be a valid draft label")
            if key == "replace" and not isinstance(item["record"], dict):
                _problem(result, f"replace {position}: record must be an object")
            if key == "close" and (
                not isinstance(item["reason"], str) or not item["reason"].strip()
            ):
                _problem(result, f"close {position}: reason must be nonempty text")
    try:
        _json_line(payload)
    except (TypeError, ValueError, UnicodeError) as error:
        _problem(result, f"revision is not representable as JSON/UTF-8: {error}")
    return not result["problems"]


def _prepare(root, payload, result):
    check_room_paths(root)
    path = root / "waiting" / result["name"]
    harvested = root / "harvested" / result["name"]
    if harvested.exists() or harvested.is_symlink():
        raise StoreError("a harvested list cannot be revised")
    note = _read_note(path)
    current = _read_state(path, note)
    result["current_state"] = current
    if current != payload["expected_state"]:
        result["state"] = "conflict"
        _problem(
            result,
            "the list changed; read its current state and answers before revising",
        )
        return None
    targets = [
        item["label"] for key in ("replace", "close") for item in payload.get(key, [])
    ]
    if len(set(targets)) != len(targets):
        _problem(result, "each draft may be replaced or closed only once per revision")
    inactive = set(note["changes"]["replaced"]) | set(note["changes"]["closed"])
    for label in targets:
        if label not in note["labels"]:
            _problem(result, f"draft {label!r} is unknown")
        elif label in note["entered"]:
            _problem(
                result, f"draft {label!r} is already entered and cannot be changed"
            )
        elif label in inactive:
            _problem(result, f"draft {label!r} is already replaced or closed")
    records = payload.get("add", []) + [
        item["record"] for item in payload.get("replace", [])
    ]
    labels = []
    for record in records:
        label = record.get("label") if isinstance(record, dict) else None
        if not isinstance(label, str):
            _problem(result, "every added or replacement record needs a new label")
        elif label in note["labels"] or label in labels:
            _problem(
                result,
                f"draft label {label!r} is already used; a revision needs a new label",
            )
        else:
            labels.append(label)
    if result["problems"]:
        return None
    return path, note, records


def _updated_note(note, payload):
    changes = {
        "revision": note["changes"]["revision"] + 1,
        "replaced": dict(note["changes"]["replaced"]),
        "closed": dict(note["changes"]["closed"]),
    }
    changes["replaced"].update(
        {item["label"]: item["record"]["label"] for item in payload.get("replace", [])}
    )
    changes["closed"].update(
        {item["label"]: item["reason"] for item in payload.get("close", [])}
    )
    records = payload.get("add", []) + [
        item["record"] for item in payload.get("replace", [])
    ]
    # Escape angle brackets so free-text reasons cannot end the HTML comment.
    encoded = _json_line(changes).replace("<", "\\u003c").replace(">", "\\u003e")
    comment = f"{_MARKER} {encoded} -->"
    output = []
    for number, line in enumerate(note["lines"]):
        if number == note["closing"]:
            output.extend(_json_line(record) + "\n" for record in records)
        if number == note["metadata_line"]:
            ending = (
                "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
            )
            output.append(comment + ending)
        else:
            output.append(line)
        if number == note["closing"] and note["metadata_line"] is None:
            if not line.endswith(("\n", "\r")):
                output.append("\n")
            output.append(comment + "\n")
    return "".join(output), changes


def _replace_note(path, text):
    """Install a fully flushed replacement; caller holds the shared room lock."""
    descriptor, temporary = tempfile.mkstemp(
        prefix=".waiting-revision-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), stat.S_IMODE(path.stat().st_mode))
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        try:
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError as error:
            return f"the complete revision is visible but directory durability could not be confirmed: {error}"
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass
    return None


def revise_waiting_list(
    root, payload, *, write=False, door=None, werkbank_url=None
) -> dict:
    """Preview or apply an append-preserving edit after checking only new Belege."""
    werkbank_url = werkbank_url or default_werkbank_url()
    root = Path(root)
    result = _result(root)
    result.update(
        updated=False,
        dry_run=not write,
        check_scope="new_records_only",
        werkbank_base_url=werkbank_url,
    )
    if not _check_request(payload, result):
        return result
    try:
        prepared = _prepare(root, payload, result)
        if prepared is None:
            return result
        path, note, records = prepared
        if records:
            checked = check_waiting_list(
                root,
                {
                    "name": result["name"],
                    "title": "Waiting-list revision",
                    "records": records,
                },
                door=door,
                werkbank_url=werkbank_url,
            )
            for key in ("problems", "warnings", "drafts", "verification"):
                result[key] = checked[key]
            if not checked["ok"]:
                return result
        else:
            result["verification"]["state"] = "not_needed"
        result["warnings"].append(
            "Source verification covers new records only; earlier drafts were not reverified."
        )
        result["preview"] = {
            "added": payload.get("add", []),
            "replaced": payload.get("replace", []),
            "closed": payload.get("close", []),
        }
        result["path"] = str(path)
        result["werkbank_url"] = (
            werkbank_url.rstrip("/") + "/liste/" + quote(result["name"], safe="")
        )
        if write:
            # Source calls occur outside the lock. Re-read the guard and targets
            # inside it, so an intervening answer or ingestion wins the race.
            with lock_waiting_room(root):
                prepared = _prepare(root, payload, result)
                if prepared is None:
                    return result
                path, note, _ = prepared
                text, changes = _updated_note(note, payload)
                warning = _replace_note(path, text)
                result["updated"] = True
                if warning:
                    result["warnings"].append(warning)
                    result["durability_confirmed"] = False
                else:
                    result["durability_confirmed"] = True
        else:
            _, changes = _updated_note(note, payload)
        result["previous_state"] = dict(result["current_state"])
        result["next_state"] = {
            **result["current_state"],
            "revision": changes["revision"],
        }
        result["changes"] = changes
        if write:
            result["current_state"] = dict(result["next_state"])
            for draft in result["drafts"]:
                draft["werkbank_url"] = (
                    result["werkbank_url"] + "#" + quote(draft["label"], safe="")
                )
        result["ok"] = True
        result["state"] = (
            ("partly_entered" if note["entered"] else "waiting") if write else "ready"
        )
        return result
    except (StoreError, OSError, UnicodeError, ValueError) as error:
        return _problem(result, f"cannot revise waiting list: {error}")
