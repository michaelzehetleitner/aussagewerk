"""A draft's Fassungen: every wording of its sentence while it waits (L2, L4, L6).

Which act this serves: none.  A new Fassung changes nothing in the store; it
is preparation in the waiting room, like writing a list (L4, "A new Fassung
of a draft").  It decides which sentence Ingest from a list enters.

The list's block keeps each draft's FIRST Fassung exactly as the list was
published; the note is never rewritten for a Fassung.  Every later Fassung is
one line in `<list stem>.wordings.jsonl` beside the list, append-only, and
only `waiting reword` (this module) writes it::

    {"label": "M23", "wording": 2, "text": "…", "text_lang": "de",
     "by": "OWNER_TOKEN", "where": "viewer", "where_detail": "note example-garten",
     "at": "2026-09-30T14:02:11Z"}

  wording       counts per draft, one above the latest, from 2
  by            OWNER_TOKEN or agent: who wrote the sentence
  where         thread, werkbank, viewer (a note card in the Beleg viewer) or
                forschungsbank (a chain row)
  where_detail  which thread, note or chain; free text or null
  at            the door's clock, UTC to the second

A draft's current Fassung is its line with the highest number, or the
block's sentence where it has none.  The file moves with the list to the
harvested folder (ingest.finish_list), never at a partial entry.

The guard, under the waiting room's lock: the list waits (not harvested), the
draft is open (neither entered nor replaced nor closed), the writer saw the
latest Fassung (`based_on`), and the sentence passes the ingestion format's
rules for a sentence.  A request based on an older Fassung is refused and
hands the newer one back; a sentence equal to the latest writes nothing.

A mark to enter (door/lists.py, the answer's `wording`) holds for the Fassung
Owner saw and for any later Fassung of his own; it lapses when an agent writes a
later one, until he marks again.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import quote

from . import lists, persons
from .store import StoreError, owner_token

WORDINGS_SUFFIX = ".wordings.jsonl"
# Who wrote a Fassung: the owner (person.owner_token) or an agent.
def by_values() -> tuple:
    return (owner_token(), "agent")


def known_by_values() -> tuple:
    """Who may have written a Fassung read back: also every person of the store's list."""
    return tuple(dict.fromkeys(by_values() + tuple(persons.names() or ())))


WHERE = ("thread", "werkbank", "viewer", "forschungsbank")
LANGS = ("de", "en")
LINE_KEYS = ("label", "wording", "text", "text_lang", "by", "where", "where_detail", "at")
REQUEST_KEYS = ("name", "label", "based_on", "text", "text_lang", "by", "where", "where_detail")
REQUIRED_KEYS = ("name", "label", "based_on", "text", "by", "where")
DETAIL_LENGTH = 300

REWORD_HELP = """\
Add a new Fassung (wording) of one open draft's sentence in the waiting room.
It changes nothing in the store and nothing else in the list: the label, the
Belege and Owner's marks stay, except that his mark to enter lapses after an
agent's Fassung until he marks again at the Werkbank.  Read waiting status
NAME --json first and copy the draft's `wording` into `based_on`:

  {
    "name": "research-topic",
    "label": "M23",
    "based_on": 1,
    "text": "The new sentence, verbatim.",
    "text_lang": "de",
    "by": "agent",
    "where": "thread",
    "where_detail": "the thread's name"
  }

by is OWNER_TOKEN or agent: a thread writes agent, or OWNER_TOKEN only for Owner's own words from
the chat, verbatim.  where is thread, werkbank, viewer (a note card in the
Beleg viewer) or forschungsbank (a chain row); where_detail names the thread,
note or chain (optional).  text_lang defaults to the current Fassung's.

A request based on an older Fassung is refused (state conflict) and hands the
current one back in `current`: read it and discuss before trying again.  A
sentence equal to the current one writes nothing (state unchanged).  An
entered, replaced or closed draft, or a harvested list, takes no Fassung; a
statement already in the store changes its wording only by korrigieren in a
sitting.  Without --write this previews; with --write, on Owner's word, one line
is appended to <list stem>.wordings.jsonl.  Only the latest Fassung enters.
"""


# --- reading ----------------------------------------------------------------


def wordings_path(list_path: Path) -> Path:
    """Where a list's later Fassungen lie: beside it, `<list stem>.wordings.jsonl`."""
    list_path = Path(list_path)
    return list_path.with_name(list_path.stem + WORDINGS_SUFFIX)


def is_wordings_file(path: Path) -> bool:
    return Path(path).name.endswith(WORDINGS_SUFFIX)


def whole_number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def sentence_problems(text, lang) -> list[str]:
    """The ingestion format's rules for a sentence and its language (ingest.check_record)."""
    out = []
    if not isinstance(text, str) or not text.strip():
        out.append("text is missing — a Fassung is a sentence")
    if lang not in LANGS:
        out.append(f"text_lang {lang!r} is neither 'de' nor 'en'")
    return out


def check_line(line, labels, expected: dict) -> list[str]:
    """Every refusal one stored line earns; `expected` is the next number per label."""
    if not isinstance(line, dict):
        return ["not an object"]
    if set(line) != set(LINE_KEYS):
        return ["keys must be exactly " + ", ".join(LINE_KEYS)]
    out = []
    label = line["label"]
    if label not in labels:
        return [f"label {label!r} is no draft of this list"]
    if not whole_number(line["wording"]) or line["wording"] != expected.get(label, 2):
        out.append(f"{label}: wording {line['wording']!r} where {expected.get(label, 2)} is next")
    out += [f"{label}: {p}" for p in sentence_problems(line["text"], line["text_lang"])]
    if line["by"] not in known_by_values():
        out.append(f"{label}: by {line['by']!r} is none of " + ", ".join(known_by_values()))
    if line["where"] not in WHERE:
        out.append(f"{label}: where {line['where']!r} is none of " + ", ".join(WHERE))
    if line["where_detail"] is not None and not isinstance(line["where_detail"], str):
        out.append(f"{label}: where_detail must be free text or null")
    if not isinstance(line["at"], str) or not line["at"]:
        out.append(f"{label}: at must be the moment written")
    return out


def read_wordings(path: Path, labels) -> tuple[dict, list[str]]:
    """label → its later Fassungen in order, and every problem on the way.

    A missing file is no later Fassung yet, not a problem.  Only the door
    writes the file; a line that breaks its shape or its numbering is named
    and left out, and whoever acts on the list refuses while it is there.
    """
    path = Path(path)
    if path.is_symlink():
        return {}, [f"{path.name} must not be read through a symlink"]
    if not path.exists():
        return {}, []
    if not path.is_file():
        return {}, [f"{path.name} is not a regular file"]
    out: dict = {}
    expected: dict = {}
    problems: list = []
    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not text.strip():
            continue
        try:
            line = json.loads(text)
        except json.JSONDecodeError as error:
            problems.append(f"{path.name} line {number}: not JSON ({error})")
            continue
        found = check_line(line, set(labels), expected)
        if found:
            problems += [f"{path.name} line {number}: {p}" for p in found]
            continue
        out.setdefault(line["label"], []).append(line)
        expected[line["label"]] = line["wording"] + 1
    return out, problems


def count_lines(path: Path) -> int:
    """Physical lines, including invalid ones: any newer write makes a guard stale."""
    path = Path(path)
    if not path.is_file():
        return 0
    return sum(bool(line.strip()) for line in path.read_bytes().split(b"\n"))


def first_by(record: dict) -> str:
    """Who wrote a draft's first Fassung, read from `proposed` (door/lists.py)."""
    owner, proposed = owner_token(), record.get("proposed")
    if proposed == owner or proposed in (persons.names() or ()):
        return proposed
    return "agent"


def first_wording(record: dict) -> dict:
    """The block's sentence as Fassung 1; its where and when are the list's own.

    An alternative's first sentence is Owner's, written at the Werkbank when he
    made it (door/waiting_alternatives.py).
    """
    alternative = record.get("alternative_of") if isinstance(record.get("alternative_of"), dict) else None
    return {
        "wording": 1,
        "text": record.get("text"),
        "text_lang": record.get("text_lang") or "de",
        "by": first_by(record),
        "where": "werkbank" if alternative else None,
        "where_detail": None,
        "at": alternative.get("at") if alternative else None,
    }


def history(record: dict, lines: list | None) -> list[dict]:
    """Every Fassung of one draft, oldest first, the list's own first."""
    return [first_wording(record)] + [
        {key: line[key] for key in LINE_KEYS if key != "label"} for line in lines or []
    ]


def current(record: dict, lines: list | None) -> dict:
    return history(record, lines)[-1]


def answer_wording(answer: dict | None) -> int:
    """The Fassung an answer was made on; an answer without the key, on the first."""
    value = (answer or {}).get("wording")
    return value if whole_number(value) and value >= 1 else 1


def mark_lapsed(answer: dict | None, lines: list | None) -> bool:
    """A mark to enter lapses on a later Fassung by an agent (L2, say-so)."""
    if not answer or not answer.get("enter"):
        return False
    seen = answer_wording(answer)
    return any(line["by"] == "agent" and line["wording"] > seen for line in lines or [])


# --- writing ------------------------------------------------------------------


def line_text(value: dict) -> str:
    """One JSON line in the file's own key order; separators Python splits on escaped."""
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    for character in ("\u0085", " ", " "):
        text = text.replace(character, f"\\u{ord(character):04x}")
    text.encode("utf-8")  # refuse lone surrogates before anything is written
    return text


def append_line(path: Path, line: dict) -> None:
    """Append one line, flushed and synced; the caller holds the waiting room's lock."""
    path = Path(path)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise StoreError(f"{path.name} must be a regular file")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line_text(line) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _result(root: Path, write: bool) -> dict:
    return {
        "ok": False,
        "name": None,
        "label": None,
        "state": "invalid",
        "store": str(Path(root).resolve()),
        "dry_run": not write,
        "written": False,
        "problems": [],
        "warnings": [],
        "current": None,
        "wording": None,
        "path": None,
        "werkbank_url": None,
    }


def check_request(payload, result: dict) -> bool:
    """The request's shape, before anything is read."""
    from .waiting_submission import normalise_name

    if not isinstance(payload, dict):
        result["problems"].append("a reword request must be one JSON object")
        return False
    unknown = set(payload) - set(REQUEST_KEYS)
    if unknown:
        result["problems"].append("unknown reword keys: " + ", ".join(sorted(map(str, unknown))))
    missing = [key for key in REQUIRED_KEYS if key not in payload]
    if missing:
        result["problems"].append("missing reword keys: " + ", ".join(missing))
    try:
        result["name"] = normalise_name(payload.get("name"))
    except StoreError as error:
        result["problems"].append(str(error))
    label = payload.get("label")
    if not isinstance(label, str) or not lists.LABEL.fullmatch(label):
        result["problems"].append("label must be a draft's label")
    else:
        result["label"] = label
    based_on = payload.get("based_on")
    if not whole_number(based_on) or based_on < 1:
        result["problems"].append("based_on must be the number of the Fassung you saw (1 or more)")
    lang = payload.get("text_lang", "de")
    result["problems"] += sentence_problems(payload.get("text"), lang)
    if payload.get("by") not in by_values():
        result["problems"].append("by must be one of " + ", ".join(by_values()))
    if payload.get("where") not in WHERE:
        result["problems"].append("where must be one of " + ", ".join(WHERE))
    detail = payload.get("where_detail")
    if detail is not None and (not isinstance(detail, str) or len(detail) > DETAIL_LENGTH):
        result["problems"].append(f"where_detail must be free text of at most {DETAIL_LENGTH} characters")
    if not result["problems"]:
        try:
            line_text(payload)
        except (TypeError, ValueError, UnicodeError) as error:
            result["problems"].append(f"request is not representable as JSON/UTF-8: {error}")
    return not result["problems"]


def _guard(root: Path, payload: dict, result: dict):
    """Everything the guard reads, read again each time; None when it refuses."""
    from .waiting_revision import _read_note, read_list_state
    from .waiting_storage import check_room_paths

    check_room_paths(root)
    name, label = result["name"], result["label"]
    path = root / "waiting" / name
    harvested = root / "harvested" / name
    if harvested.exists() or harvested.is_symlink():
        result["state"] = "refused"
        result["problems"].append(
            f"{name} is harvested: its drafts entered or were closed, and take no Fassung"
        )
        return None
    if path.is_symlink() or not path.is_file():
        result["state"] = "missing"
        result["problems"].append(f"no list {name!r} waits in the waiting room")
        return None
    note = _read_note(path)
    records = {record["label"]: record for _, record in note["rows"]}
    if label not in records:
        result["state"] = "missing"
        result["problems"].append(f"{name} has no draft {label!r}")
        return None
    lines, problems = read_wordings(wordings_path(path), records)
    record = records[label]
    latest = current(record, lines.get(label))
    result["current"] = latest
    result["current_state"] = read_list_state(path)
    result["path"] = str(wordings_path(path).relative_to(root))
    if label in note["entered"]:
        result["state"] = "refused"
        result["problems"].append(
            f"{label} entered as {note['entered'][label]}; a statement in the store "
            "changes its wording only by korrigieren in a sitting"
        )
        return None
    if label in note["changes"]["replaced"]:
        result["state"] = "refused"
        result["problems"].append(
            f"{label} was replaced by {note['changes']['replaced'][label]}; reword that draft"
        )
        return None
    if label in note["changes"]["closed"]:
        result["state"] = "refused"
        result["problems"].append(f"{label} is closed: {note['changes']['closed'][label]}")
        return None
    if problems:
        result["state"] = "invalid"
        result["problems"] += problems
        return None
    if payload["based_on"] != latest["wording"]:
        result["state"] = "conflict"
        result["problems"].append(
            f"{label} has Fassung {latest['wording']}, and this request is based on "
            f"Fassung {payload['based_on']}: read the current one and decide again"
        )
        return None
    return path, record, latest


def reword_draft(root, payload, *, write: bool = False, werkbank_url: str | None = None) -> dict:
    """`waiting reword`: preview or append one new Fassung of an open draft."""
    from .waiting_storage import lock_waiting_room, read_waiting_room
    from .waiting_submission import default_werkbank_url

    root = Path(root)
    result = _result(root, write)
    werkbank_url = werkbank_url or default_werkbank_url()
    if not check_request(payload, result):
        return result
    lang = payload.get("text_lang")
    try:
        room = lock_waiting_room if write else read_waiting_room
        with room(root):
            guarded = _guard(root, payload, result)
            if guarded is None:
                return result
            path, record, latest = guarded
            result["werkbank_url"] = (
                werkbank_url.rstrip("/") + "/liste/" + quote(path.name, safe="")
                + "#" + quote(result["label"], safe="")
            )
            text_lang = lang if lang is not None else latest["text_lang"]
            if payload["text"] == latest["text"] and text_lang == latest["text_lang"]:
                result.update(ok=True, state="unchanged", wording=latest)
                result["warnings"].append("the sentence equals the current Fassung; nothing written")
                return result
            from .lists import stamp_now

            line = {
                "label": result["label"],
                "wording": latest["wording"] + 1,
                "text": payload["text"],
                "text_lang": text_lang,
                "by": payload["by"],
                "where": payload["where"],
                "where_detail": payload.get("where_detail"),
                "at": stamp_now(),
            }
            result["wording"] = {key: line[key] for key in LINE_KEYS if key != "label"}
            if not write:
                result.update(ok=True, state="ready")
                return result
            append_line(wordings_path(path), line)
            from .waiting_revision import read_list_state

            result.update(ok=True, state="written", written=True)
            result["previous"] = latest
            result["current"] = result["wording"]
            result["current_state"] = read_list_state(path)
            return result
    except (StoreError, OSError, UnicodeError, ValueError) as error:
        result["state"] = "error"
        result["problems"].append(f"cannot reword: {error}")
        return result
