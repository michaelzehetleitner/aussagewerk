"""Check, publish and inspect waiting lists without entering statements.

The note is the only submission record. Verification belongs to the current
check's result, never to the stored drafts or to a later status response.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import ingest, lists, profile, waiting
from .store import StoreError, load_store, owner_token
from .waiting_storage import (
    check_room_paths,
    lock_waiting_room,
    publish_note,
    read_waiting_room,
)

def default_werkbank_url() -> str:
    """The Werkbank on loopback, at the profile's services.werkbank_port."""
    return f"http://127.0.0.1:{profile.port('werkbank_port')}"


_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,179}\Z")
_ARCHIVED = re.compile(
    r"ingested (?P<at>\S+) · (?P<count>\d+) statements "
    r"(?:S-\d+–S-\d+|none) · trace \S+ · Dolt commit \S+\Z"
)


def normalise_name(name) -> str:
    if (
        not isinstance(name, str)
        or not _NAME.fullmatch(name)
        or ".." in name
        or name.endswith(".")
    ):
        raise StoreError(
            "name must be a visible basename of letters, digits, '.', '_' or '-'"
        )
    return name[:-3] + ".md" if name.lower().endswith(".md") else name + ".md"


def _result(root: Path, name=None, *, state="invalid") -> dict:
    return {
        "ok": False,
        "name": name,
        "state": state,
        "store": str(Path(root).resolve()),
        "problems": [],
        "warnings": [],
        "drafts": [],
        "werkbank_url": None,
        "verification": {
            "state": "not_performed",
            "supplied": 0,
            "checked": 0,
            "verified": 0,
            "failed": 0,
        },
    }


def _problem(result: dict, message: str) -> dict:
    result["ok"] = False
    result["problems"].append(message)
    return result


def _json_line(value) -> str:
    # Python's splitlines() (used by the existing readers) also splits these
    # Unicode separators; escaping them preserves the actual record strings.
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
    for character in ("\u0085", "\u2028", "\u2029"):
        text = text.replace(character, f"\\u{ord(character):04x}")
    text.encode("utf-8")  # refuse lone surrogates before publication
    return text


def _render_note(payload: dict) -> str:
    parts = [f"# {payload['title']}\n\n"]
    context = payload.get("context")
    if context:
        # Blockquoted prose cannot open ingestion fences or counterfeit the
        # entered-lines reader, which strips whitespace but not the '>' marker.
        parts.append("\n".join("> " + line for line in context.splitlines()) + "\n\n")
    parts.append("```jsonl\n")
    parts.extend(_json_line(record) + "\n" for record in payload["records"])
    parts.append("```\n")
    return "".join(parts)


def _check_envelope(payload, result: dict) -> bool:
    if not isinstance(payload, dict):
        _problem(result, "a waiting submission must be one JSON object")
        return False
    unknown = set(payload) - {"name", "title", "context", "records"}
    if unknown:
        _problem(result, "unknown submission keys: " + ", ".join(map(str, unknown)))
    try:
        result["name"] = normalise_name(payload.get("name"))
    except StoreError as error:
        _problem(result, str(error))
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip() or title.splitlines() != [title]:
        _problem(result, "title must be nonempty text on one line")
    if "context" in payload and not isinstance(payload["context"], str):
        _problem(result, "context must be free text")
    records = payload.get("records")
    if not isinstance(records, list) or not records:
        _problem(result, "records must be a nonempty list")
    try:
        _json_line(payload)
    except (TypeError, ValueError, UnicodeError) as error:
        _problem(result, f"submission is not representable as JSON/UTF-8: {error}")
    return not result["problems"]


def _check_field_types(record: dict, number: int) -> list[str]:
    """Guard legacy validators' dictionary/set lookups without changing values."""
    problems = []
    for key in lists.LIST_KEYS:
        if key not in record:
            problems.append(f"record {number}: missing required list field {key!r}")
    for key in ("label", "proposed", "assessment"):
        if key in record and not isinstance(record[key], str):
            problems.append(f"record {number}: {key} must be text")
    if "similar" in record:
        if not isinstance(record["similar"], list):
            problems.append(f"record {number}: similar must be a list")
        else:
            for position, item in enumerate(record["similar"], 1):
                if isinstance(item, dict) and not isinstance(item.get("mark"), str):
                    problems.append(
                        f"record {number}, similar {position}: mark must be text"
                    )
    for key in ("derived_from", "supports"):
        value = record.get(key)
        if value is not None and (
            not isinstance(value, list)
            or not all(isinstance(item, str) for item in value)
        ):
            problems.append(f"record {number}: {key} must be a list of statement ids")
    return problems


def check_waiting_list(
    root,
    payload,
    *,
    door=None,
    verify_belege=True,
    werkbank_url=None,
) -> dict:
    """Validate unchanged drafts and references; optionally check every given Beleg."""
    werkbank_url = werkbank_url or default_werkbank_url()
    root = Path(root)
    result = _result(root)
    result["check_scope"] = (
        "sources_and_references" if verify_belege else "structure_and_references"
    )
    result["werkbank_base_url"] = werkbank_url
    if not _check_envelope(payload, result):
        return result
    try:
        check_room_paths(root)
        store = load_store(root)
        kinds = ingest.load_kinds(root)
    except (StoreError, OSError, ValueError) as error:
        return _problem(result, f"cannot read the store: {error}")
    rows = []
    for number, record in enumerate(payload["records"], 1):
        draft = {
            "position": number,
            "label": None,
            "problems": [],
            "warnings": [],
            "similar": [],
            "belege": [],
            "werkbank_url": None,
        }
        result["drafts"].append(draft)
        if not isinstance(record, dict):
            draft["problems"].append(f"record {number}: must be an object")
        else:
            draft["label"] = record.get("label")
            draft["text"] = record.get("text")
            draft["problems"] += _check_field_types(record, number)
            if not draft["problems"]:
                # This is shape/reference checking, NOT ingestion or an Owner act.
                # by=the owner only permits a waiting draft without direct Belege.
                draft["problems"] += ingest.check_record(
                    record, number, owner_token(), store, kinds
                )
            if not draft["problems"]:
                rows.append((number, record))
                for similar in record["similar"]:
                    sid = similar["id"]
                    statement = store.by_id.get(sid)
                    draft["similar"].append(
                        {
                            "id": sid,
                            "known": statement is not None,
                            "text": statement.text if statement else None,
                            "status": statement.status if statement else None,
                        }
                    )
                    if statement is None:
                        draft["warnings"].append(
                            f"{record['label']}: similar statement {sid!r} is unknown"
                        )
                if not record.get("belege"):
                    draft["warnings"].append(
                        f"{record['label']}: no direct Belege supplied; no source evidence verified"
                    )
        result["problems"] += draft["problems"]
        result["warnings"] += draft["warnings"]
    result["problems"] += lists.check_labels(rows)
    if result["problems"]:
        return result
    supplied = sum(len(record.get("belege") or []) for _, record in rows)
    verification = result["verification"]
    verification["supplied"] = supplied
    verification["state"] = "not_requested" if not verify_belege else "not_needed"
    if verify_belege and supplied:
        try:
            active_door, trace = ingest.open_belegwerk(door)
        except StoreError as error:
            verification["state"] = "unavailable"
            return _problem(result, f"source verification unavailable: {error}")
        moment = ingest.now()
        for draft, (_, record) in zip(result["drafts"], rows):
            for position, beleg in enumerate(record.get("belege") or [], 1):
                try:
                    report = ingest.verify_beleg(active_door, trace, beleg, moment)
                except (
                    StoreError,
                    OSError,
                    RuntimeError,
                    TypeError,
                    ValueError,
                    KeyError,
                    AttributeError,
                ) as error:
                    report = {
                        "verified": False,
                        "reason": f"source verification failed: {error}",
                    }
                draft["belege"].append({"position": position, **report})
                verification["checked"] += 1
                verification["verified"] += int(report.get("verified") is True)
                if report.get("verified") is not True:
                    verification["failed"] += 1
                    problem = f"{record['label']}, Beleg {position}: {report.get('reason') or 'not verified'}"
                    draft["problems"].append(problem)
                    result["problems"].append(problem)
        verification["state"] = "failed" if verification["failed"] else "passed"
    result["ok"] = not result["problems"]
    result["state"] = "checked" if result["ok"] else "invalid"
    return result


def _existing_paths(root: Path, name: str) -> list[Path]:
    check_room_paths(root)
    paths = []
    for room in ("waiting", "harvested"):
        path = root / room / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise StoreError(
                f"{room}/{name} must be a regular note, not a symlink or directory"
            )
        if path.exists():
            paths.append(path)
    return paths


def _valid_moment(value: str) -> bool:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


def _read_context(text: str, title: str | None) -> str | None:
    """Recover only this module's safely quoted prose, not arbitrary Markdown."""
    prefix = f"# {title}\n\n"
    if not text.startswith(prefix):
        return None
    body = text[len(prefix) :]
    block = re.search(r"(?m)^```jsonl\n", body)
    if block is None:
        return None
    context = body[: block.start()]
    if not context:
        return ""
    lines = context.removesuffix("\n\n").splitlines()
    if not all(line.startswith("> ") for line in lines):
        return None
    return "\n".join(line[2:] for line in lines)


def _same_note(path: Path, canonical: str, labels: set[str]) -> bool:
    text = path.read_bytes().decode("utf-8")
    if not text.startswith(canonical):
        return False
    tail = text[len(canonical) :].splitlines()
    seen = set()
    for position, line in enumerate(tail):
        match = lists.ENTERED.fullmatch(line)
        if match and _valid_moment(match["at"]):
            answers = match["answers"]
            if not answers.startswith(path.stem + ".answers.") or not answers.endswith(
                ".jsonl"
            ):
                return False
            if "/" in answers or "\\" in answers:
                return False
            for raw in match["pairs"].split(", "):
                pair = lists.PAIR.fullmatch(raw)
                if not pair or pair["label"] not in labels or pair["label"] in seen:
                    return False
                seen.add(pair["label"])
            continue
        archive = _ARCHIVED.fullmatch(line)
        if (
            archive
            and path.parent.name == "harvested"
            and position == len(tail) - 1
            and _valid_moment(archive["at"])
        ):
            continue
        return False
    return True


def read_waiting_status(root, name, *, werkbank_url=None) -> dict:
    """Return one consistent view while managed writers are excluded."""
    werkbank_url = werkbank_url or default_werkbank_url()
    try:
        with read_waiting_room(Path(root)):
            return _read_waiting_status(root, name, werkbank_url=werkbank_url)
    except (StoreError, OSError) as error:
        return _problem(_result(Path(root), state="error"), str(error))


def _read_waiting_status(root, name, *, werkbank_url=None) -> dict:
    """Read note, current answers, Fassungen and entry footer; this verifies no evidence.

    Per draft `text` and `text_lang` are its current Fassung, `record` the
    draft exactly as the list holds it, `wording` the current Fassung's
    number, `wordings` every Fassung oldest first (door/waiting_wordings.py)
    and `mark_lapsed` whether Owner's mark to enter lapsed after an agent's
    later Fassung.  `alternative_of` names the draft and Fassung an
    alternative was made from (null for others), `alternatives` the labels of
    the alternatives made from a draft (door/waiting_alternatives.py).
    `current_state` also counts the Fassungen file's lines.
    """
    werkbank_url = werkbank_url or default_werkbank_url()
    root = Path(root)
    result = _result(root, state="missing")
    result["werkbank_base_url"] = werkbank_url
    try:
        result["name"] = normalise_name(name)
        paths = _existing_paths(root, result["name"])
        if not paths:
            return _problem(
                result, f"no waiting or harvested list named {result['name']!r}"
            )
        if len(paths) != 1:
            result["state"] = "conflict"
            return _problem(
                result,
                "the list exists in both waiting and harvested; no location was chosen",
            )
        path = paths[0]
        note = waiting.read_note(root, path)
        result["title"] = note["title"]
        result["context"] = _read_context(
            path.read_text(encoding="utf-8"), note["title"]
        )
        result["path"] = str(path.resolve())
        result["relative_path"] = str(path.relative_to(root))
        result["problems"] += note["problems"]
        rows = []
        for item in note["records"]:
            result["problems"] += item["problems"]
            record = item["record"]
            if isinstance(record, dict):
                problems = _check_field_types(record, item["line"])
                if not problems:
                    problems = lists.check_list_fields(record, item["line"])
                result["problems"] += problems
                if not problems:
                    rows.append((item["line"], record))
        result["problems"] += lists.check_labels(rows)
        if result["problems"]:
            result["state"] = "invalid"
            return result
        drafts = {record["label"]: record for _, record in rows}
        entered = lists.entered_labels(path)
        answers, problems = lists.read_answers_for_list(path, drafts)
        result["problems"] += problems
        from .waiting_wordings import history, mark_lapsed, read_wordings, wordings_path

        wordings, problems = read_wordings(wordings_path(path), drafts)
        result["problems"] += problems
        from .waiting_revision import read_list_changes, read_list_state

        changes = read_list_changes(path)
        result["current_state"] = read_list_state(path)
        result["changes"] = changes
        harvested = path.parent.name == "harvested"
        result["state"] = (
            "harvested" if harvested else ("partly_entered" if entered else "waiting")
        )
        if not harvested:
            result["werkbank_url"] = (
                werkbank_url.rstrip("/") + "/liste/" + quote(path.name, safe="")
            )

        def draft_state(label):
            if label in entered:
                return "entered"
            if label in changes["replaced"]:
                return "replaced"
            if label in changes["closed"]:
                return "closed"
            return "marked" if label in answers else "unreviewed"

        from .waiting_alternatives import alternatives_of

        made = alternatives_of(drafts)
        active = [
            (0, record) for label, record in drafts.items()
            if label not in changes["replaced"] and label not in changes["closed"]
        ]
        counted, marks_from = lists.block_answers(active, answers, entered)
        detached = lists.detached_labels(answers)
        result["drafts"] = []
        for label, record in drafts.items():
            fassungen = history(record, wordings.get(label))
            state = draft_state(label)
            result["drafts"].append(
                {
                    "label": label,
                    "text": fassungen[-1]["text"],
                    "text_lang": fassungen[-1]["text_lang"],
                    "wording": fassungen[-1]["wording"],
                    "wordings": fassungen,
                    "mark_lapsed": state == "marked"
                    and mark_lapsed(answers.get(label), wordings.get(label)),
                    "alternative_of": record.get("alternative_of"),
                    "alternatives": made.get(label, []),
                    "record": record,
                    "state": state,
                    "statement_id": entered.get(label),
                    "replaced_by": changes["replaced"].get(label),
                    "closed_reason": changes["closed"].get(label),
                    "answer": counted.get(label),
                    "marks_from": marks_from.get(label),
                    # Owner detached this alternative from its block: it waits for a
                    # thread to replace it by a draft with the Belege that carry
                    # it; his note holds the passages he pasted (lists.py).
                    "detached": label in detached and state == "marked",
                    "werkbank_url": result["werkbank_url"] + "#" + quote(label, safe="")
                    if result["werkbank_url"]
                    else None,
                }
            )
        result["counts"] = {
            state: sum(draft["state"] == state for draft in result["drafts"])
            for state in ("unreviewed", "marked", "entered", "replaced", "closed")
        }
        result["counts"]["open"] = (
            result["counts"]["unreviewed"] + result["counts"]["marked"]
        )
        result["counts"]["detached"] = sum(draft["detached"] for draft in result["drafts"])
        result["ok"] = not result["problems"]
    except (StoreError, OSError, UnicodeError, ValueError) as error:
        _problem(result, str(error))
    return result


def publish_waiting_list(
    root,
    payload,
    *,
    write=False,
    door=None,
    werkbank_url=None,
) -> dict:
    """Publish a whole verified draft list; default dry run writes nothing."""
    werkbank_url = werkbank_url or default_werkbank_url()
    root = Path(root)
    result = _result(root)
    result.update({"dry_run": not write, "published": False, "existing": False})
    if not _check_envelope(payload, result):
        return result
    canonical = _render_note(payload)
    labels = {
        record["label"]
        for record in payload["records"]
        if isinstance(record, dict) and isinstance(record.get("label"), str)
    }

    def existing_retry():
        paths = _existing_paths(root, result["name"])
        if not paths:
            return None
        if len(paths) != 1 or not _same_note(paths[0], canonical, labels):
            result["state"] = "conflict"
            return _problem(
                result,
                "this name already holds different content; the existing list was preserved",
            )
        status = _read_waiting_status(root, result["name"], werkbank_url=werkbank_url)
        status.update({"dry_run": not write, "published": False, "existing": True})
        status["warnings"].append(
            "existing list returned unchanged; source evidence was not re-verified"
        )
        return status

    try:
        # A retry is an identity/read operation, not a new publication. It must
        # still succeed after its evidence source becomes unavailable or after
        # referenced statements have changed since this draft was written.
        if _existing_paths(root, result["name"]):
            if write:
                with lock_waiting_room(root):
                    existing = existing_retry()
            else:
                with read_waiting_room(root):
                    existing = existing_retry()
            if existing is not None:
                return existing
    except (StoreError, OSError, UnicodeError, ValueError) as error:
        return _problem(result, str(error))

    result = check_waiting_list(root, payload, door=door, werkbank_url=werkbank_url)
    result["dry_run"] = not write
    result["published"] = False
    result["existing"] = False
    if not result["ok"]:
        return result

    def inspect_or_publish():
        paths = _existing_paths(root, result["name"])
        if len(paths) > 1 or (paths and not _same_note(paths[0], canonical, labels)):
            result["state"] = "conflict"
            return _problem(
                result,
                "this name already holds different content; the existing list was preserved",
            )
        if paths:
            status = _read_waiting_status(
                root, result["name"], werkbank_url=werkbank_url
            )
            for key in ("state", "path", "relative_path", "werkbank_url", "counts"):
                if key in status:
                    result[key] = status[key]
            for draft, saved in zip(result["drafts"], status["drafts"]):
                draft.update(
                    {
                        key: saved[key]
                        for key in ("state", "statement_id", "answer", "werkbank_url")
                    }
                )
            result["existing"] = True
            result["problems"] += status["problems"]
            result["ok"] = not result["problems"]
            return result
        if not write:
            result["state"] = "ready"
            return result
        path = root / "waiting" / result["name"]
        warning = publish_note(path, canonical)
        result["published"] = True
        result["durability_confirmed"] = warning is None
        if warning:
            result["warnings"].append(warning)
        result["state"] = "waiting"
        result["path"] = str(path.resolve())
        result["relative_path"] = str(path.relative_to(root))
        result["werkbank_url"] = (
            werkbank_url.rstrip("/") + "/liste/" + quote(path.name, safe="")
        )
        for draft in result["drafts"]:
            draft["state"] = "unreviewed"
            draft["werkbank_url"] = (
                result["werkbank_url"] + "#" + quote(draft["label"], safe="")
            )
        return result

    try:
        if write:
            with lock_waiting_room(root):
                return inspect_or_publish()
        with read_waiting_room(root):
            return inspect_or_publish()
    except (StoreError, OSError, UnicodeError, ValueError) as error:
        return _problem(result, f"list was not published: {error}")
