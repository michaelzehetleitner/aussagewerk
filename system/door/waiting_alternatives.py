"""Owner's alternative to a draft: a further draft beside it (L2, L4, L5, L6).

Which act this serves: none.  An alternative changes nothing in the store; it
is preparation in the waiting room, like a new Fassung.  It adds a draft that
Ingest from a list may enter, as a statement of its own.

Only the Werkbank calls this, in-process, on Owner's "+" under a draft; there is
no command-line verb, so no research thread can make one (L5).

Under the waiting room's lock the list, its Fassungen and its drafts are read
again, and the guard refuses a harvested list, a draft that is missing,
entered, replaced or closed, a `based_on` older than the draft's latest
Fassung (state `conflict`, the current Fassung handed back) and a sentence
the ingestion format refuses or that equals that Fassung.  Otherwise one
record is appended to the list's block and the list's revision rises by one,
in the same metadata line and the same atomic replacement of the note as
`waiting update --write` (door/waiting_revision.py).

The record is the original's as the list holds it, with:

  label           <base>-alt<n>: the base is the original's label without an
                  -alt<n> of its own, n the next free number, the base cut so
                  the label keeps to 40 characters
  text, text_lang Owner's sentence, its first Fassung
  proposed        OWNER_TOKEN
  assessment      naming it Owner's alternative
  alternative_of  {"label": the draft it was made from, "wording": its
                  Fassung then, "at": the moment}
  origin          the original's, plus "alternative to draft <label>,
                  Fassung <n>, made at the Werkbank <at>"

Belege, similar statements, supports, derivation, kind and terms are copied;
nothing is added, and nothing is verified again, because nothing is new:
entry re-verifies every Beleg as always.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from urllib.parse import quote

from . import lists, profile
from .store import StoreError, owner_name, owner_token
from .waiting_wordings import current, read_wordings, sentence_problems, whole_number, wordings_path

LABEL_LENGTH = 40
ALT = re.compile(r"-alt(\d+)\Z")


def base_label(label: str) -> str:
    """The label an alternative's own label is built on: without an -alt<n> of its own."""
    return ALT.sub("", label)


def next_label(base: str, labels) -> str:
    """<base>-alt<n>, n the next free number for this base, within 40 characters."""
    numbers = [
        int(match.group(1))
        for label in labels
        if (match := ALT.search(label)) and base_label(label) == base
    ]
    suffix = f"-alt{max(numbers, default=0) + 1}"
    stem = base[: LABEL_LENGTH - len(suffix)]
    label = stem + suffix
    while label in labels:  # a cut base can meet another label; count on
        numbers.append(int(ALT.search(label).group(1)))
        suffix = f"-alt{max(numbers) + 1}"
        label = base[: LABEL_LENGTH - len(suffix)] + suffix
    return label


def alternative_record(record: dict, label: str, text: str, text_lang: str,
                       latest: dict, moment: str) -> dict:
    """The new draft: the original's record with Owner's sentence and its own label."""
    out = copy.deepcopy(record)
    out.pop("alternative_of", None)
    out.update(
        label=label,
        text=text,
        text_lang=text_lang,
        proposed=owner_token(),
        assessment=(
            f"{profile.genitive(owner_name())} alternative Formulierung zu {record['label']} (Fassung "
            f"{latest['wording']}), an der Werkbank angelegt."
        ),
        alternative_of={"label": record["label"], "wording": latest["wording"], "at": moment},
    )
    note = (
        f"alternative to draft {record['label']}, Fassung {latest['wording']}, "
        f"made at the Werkbank {moment}"
    )
    origin = record.get("origin")
    out["origin"] = f"{origin.strip()}; {note}" if isinstance(origin, str) and origin.strip() else note
    return out


def alternatives_of(records: dict) -> dict:
    """label → the labels of the alternatives made from that draft, in list order."""
    out: dict = {}
    for label, record in records.items():
        made_from = record.get("alternative_of")
        if isinstance(made_from, dict) and isinstance(made_from.get("label"), str):
            out.setdefault(made_from["label"], []).append(label)
    return out


def add_alternative(root, name: str, of: str, based_on, text, text_lang=None,
                    *, werkbank_url: str | None = None) -> dict:
    """Append Owner's alternative to draft `of` to the list `name`; the Werkbank's call."""
    from .lists import stamp_now
    from .waiting_revision import _read_note, _replace_note, _updated_note, read_list_state
    from .waiting_storage import check_room_paths, lock_waiting_room
    from .waiting_submission import default_werkbank_url, normalise_name

    root = Path(root)
    result = {"ok": False, "state": "invalid", "name": None, "of": of, "label": None,
              "problems": [], "current": None, "record": None, "werkbank_url": None}
    try:
        result["name"] = normalise_name(name)
    except StoreError as error:
        result["problems"].append(str(error))
    if not isinstance(of, str) or not lists.LABEL.fullmatch(of):
        result["problems"].append("of must be a draft's label")
    if not whole_number(based_on) or based_on < 1:
        result["problems"].append("based_on must be the number of the Fassung shown (1 or more)")
    if text_lang is not None:
        result["problems"] += sentence_problems(text, text_lang)
    else:
        result["problems"] += sentence_problems(text, "de")
    if result["problems"]:
        return result
    try:
        with lock_waiting_room(root):
            check_room_paths(root)
            path = root / "waiting" / result["name"]
            harvested = root / "harvested" / result["name"]
            if harvested.exists() or harvested.is_symlink():
                result["state"] = "refused"
                result["problems"].append(f"{result['name']} is harvested; its drafts take no alternative")
                return result
            if path.is_symlink() or not path.is_file():
                result["state"] = "missing"
                result["problems"].append(f"no list {result['name']!r} waits in the waiting room")
                return result
            note = _read_note(path)
            records = {record["label"]: record for _, record in note["rows"]}
            if of not in records:
                result["state"] = "missing"
                result["problems"].append(f"{result['name']} has no draft {of!r}")
                return result
            if of in note["entered"]:
                result["state"] = "refused"
                result["problems"].append(f"{of} entered as {note['entered'][of]}; it takes no alternative")
                return result
            if of in note["changes"]["replaced"] or of in note["changes"]["closed"]:
                result["state"] = "refused"
                result["problems"].append(f"{of} is replaced or closed; it takes no alternative")
                return result
            wordings, problems = read_wordings(wordings_path(path), records)
            if problems:
                result["problems"] += problems
                return result
            latest = current(records[of], wordings.get(of))
            result["current"] = latest
            if based_on != latest["wording"]:
                result["state"] = "conflict"
                result["problems"].append(
                    f"{of} has Fassung {latest['wording']}, and this alternative was written on "
                    f"Fassung {based_on}: read the current one and decide again"
                )
                return result
            lang = text_lang if text_lang is not None else latest["text_lang"]
            if text.strip() == (latest["text"] or "").strip():
                result["state"] = "refused"
                result["problems"].append("the sentence equals the draft's current Fassung; no alternative")
                return result
            label = next_label(base_label(of), set(records))
            record = alternative_record(records[of], label, text, lang, latest, stamp_now())
            found = lists.check_list_fields(record, 0)
            if found:
                result["problems"] += found
                return result
            updated, _ = _updated_note(note, {"add": [record]})
            warning = _replace_note(path, updated)
            result.update(ok=True, state="written", label=label, record=record,
                          current_state=read_list_state(path))
            if warning:
                result["problems"].append(warning)
            base = (werkbank_url or default_werkbank_url()).rstrip("/")
            result["werkbank_url"] = (
                f"{base}/liste/{quote(path.name, safe='')}#{quote(label, safe='')}"
            )
            return result
    except (StoreError, OSError, UnicodeError, ValueError) as error:
        result["state"] = "error"
        result["problems"].append(f"cannot add the alternative: {error}")
        return result
