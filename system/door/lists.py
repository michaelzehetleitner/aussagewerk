"""lists — a list in the waiting room, the answers Owner gives on it at the Werkbank.

Which act this serves: Ingest from a list (L4), Owner's say-so shaped at the
Werkbank.  Which seams: "Werkbank to Aussagewerk", the answers file, and the
list a research thread writes into the waiting room on Owner's word (L5, L6).

A LIST is a harvest note in the ingestion format (door/ingest.py) whose
records also carry what the Werkbank shows beside each draft.  These keys are
the door's contract for it; the door reads them for the Werkbank and ignores
them at entry::

    {"text": "...", "belege": [...],
     "label": "M23",
     "proposed": "agent_text",
     "assessment": "Getragen: das zweite Motiv ...",
     "similar": [{"id": "S-828", "mark": "near", "note": "allgemeine Fassung"}]}

  label       a short name, unique in the list: letters, digits, . _ -
  proposed    who proposed the draft and how: OWNER_TOKEN (Owner's proposal),
              OWNER_TOKEN_question (Owner's question), agent_text (the agent's
              decomposition, as it stands in the text), agent_je_desto (a
              je-desto reading of the passage), agent_interpretation
  assessment  the agent's assessment, free text
  similar     statements already in the store: id, mark "same" (the same
              claim) or "near" (a near one), and an optional word on the
              difference
  alternative_of
              only on Owner's alternative to a draft (door/waiting_alternatives.py):
              {"label": the draft it was made from, "wording": that draft's
              Fassung it was made on, "at": when}; optional

The ANSWERS FILE lies beside its list, `<list stem>.answers.jsonl`, and only
the Werkbank appends to it (L5).  Each line is Owner's whole answer on one draft
at that moment; the latest line per label counts until the file is applied::

    {"label": "M23", "enter": true, "belege": [1, 2], "similar": ["S-828"],
     "note": "..." , "wording": 2, "at": "2026-09-25T18:02:11Z"}

  enter    whether the draft enters
  belege   which of the draft's Belege come along, by their position, from 1
  similar  which of its similar statements come along; they are written as
           links of type supports
  note     Owner's note, or null; it goes onto his ruling, as a sitting's does
  wording  the number of the Fassung the page showed (door/waiting_wordings.py);
           a line without it counts as made on the first.  The mark to enter
           lapses when an agent wrote a later Fassung, until Owner marks again.
  detached true on Owner's click on "loslösen" under an alternative; optional.
           A detached alternative has left its block: no mark to enter, no
           Beleg marks, no similar marks, a note of its own (where Owner pastes
           the passages that carry it).  It waits until a research thread,
           on Owner's word, replaces it by a draft of its own with the Belege
           that carry its sentence (`waiting update`); it never enters as
           it stands.

A draft enters in its LATEST Fassung, and its origin names that Fassung
(L4, L6 "A list entered in parts").

A BLOCK is an open draft with its open alternatives (`alternative_of`,
door/waiting_alternatives.py).  Its marks on Belege and similar statements
and its note are one set: while the original is open, an alternative's are
read from the original's latest answer (block_answers); the mark to enter is
each formulation's own (L2, L4, L6 "An alternative").  A detached alternative
is no member of its block.

What entered is recorded below the list's block, one line per Ingest from a
list (L6 "A list entered in parts"), and the applied answers file moves to the
harvested folder: a later say-so on the same list is a new answers file.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import persons
from . import store as store_module
from .store import StoreError

LIST_KEYS = ("label", "proposed", "assessment", "similar")
# Keys a list record may carry for the Werkbank beyond the required ones.
LIST_OPTIONAL_KEYS = ("alternative_of",)

# The owner's own two, keyed by the profile's person.owner_token (OWNER_TOKEN
# and OWNER_TOKEN_question); the agent's three are the same for everyone.
# A store with a list of persons (door/persons.py) adds each person's two.
def proposed_words() -> dict:
    owner = store_module.owner_token()
    words = {}
    for token, name in (persons.names() or {}).items():
        words[token], words[f"{token}_question"] = f"Vorschlag von {name}", f"Frage von {name}"
    words.update({owner: "dein Vorschlag", f"{owner}_question": "deine Frage", **AGENT_PROPOSED})
    return words


AGENT_PROPOSED = {
    "agent_text": "Zerlegung: steht im Text",
    "agent_je_desto": "Zerlegung: je-desto-Lesart",
    "agent_interpretation": "Zerlegung: Deutung",
}

SIMILAR_MARKS = {"same": "≡", "near": "≈"}

ANSWER_KEYS = ("label", "enter", "belege", "similar", "note", "wording", "detached", "at")
ANSWER_OPTIONAL = ("wording", "detached")
ANSWERS_SUFFIX = ".answers.jsonl"

LABEL = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
ENTERED = re.compile(
    r"^entered (?P<at>\S+) · (?P<pairs>.+?) · answers (?P<answers>\S+) · "
    r"Dolt commit (?P<commit>\S+)$"
)
PAIR = re.compile(r"^(?P<label>[A-Za-z0-9._-]+) → (?P<id>S-\d+)$")


def stamp_now() -> str:
    """The moment as the answers file writes it: UTC, to the second."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the list ---------------------------------------------------------------


def check_list_fields(record: dict, line: int) -> list[str]:
    """Every refusal the list keys of one record earn; their shape only.

    Whether a similar statement is in the store is not asked here: the
    Werkbank shows an id the store does not know as unknown, and only an id
    Owner marks is checked, at entry, as a supports link.
    """
    out = []
    label = record.get("label")
    if label is not None and (not isinstance(label, str) or not LABEL.match(label)):
        out.append(
            f"line {line}: label must be a short name of letters, digits, '.', '_' "
            "or '-'"
        )
    proposed = record.get("proposed")
    if proposed is not None and proposed not in proposed_words():
        out.append(
            f"line {line}: proposed {proposed!r} is none of " + ", ".join(proposed_words())
        )
    assessment = record.get("assessment")
    if assessment is not None and not isinstance(assessment, str):
        out.append(f"line {line}: assessment must be free text")
    alternative = record.get("alternative_of")
    if alternative is not None and (
        not isinstance(alternative, dict)
        or set(alternative) != {"label", "wording", "at"}
        or not isinstance(alternative["label"], str)
        or not LABEL.match(alternative["label"])
        or not isinstance(alternative["wording"], int)
        or isinstance(alternative["wording"], bool)
        or alternative["wording"] < 1
        or not isinstance(alternative["at"], str)
    ):
        out.append(f"line {line}: alternative_of must name label, wording and at")
    similar = record.get("similar")
    if similar is None:
        return out
    if not isinstance(similar, list):
        return out + [f"line {line}: similar must be a list"]
    seen: set = set()
    for position, item in enumerate(similar, 1):
        where = f"line {line}: similar {position}"
        if not isinstance(item, dict) or set(item) - {"id", "mark", "note"}:
            out.append(f"{where}: must be an object with id, mark and an optional note")
            continue
        sid = item.get("id")
        if not isinstance(sid, str) or not sid.strip():
            out.append(f"{where}: id must be a statement id")
        elif sid in seen:
            out.append(f"{where}: {sid} is named twice")
        else:
            seen.add(sid)
        if item.get("mark") not in SIMILAR_MARKS:
            out.append(f"{where}: mark must be 'same' or 'near'")
        if item.get("note") is not None and not isinstance(item.get("note"), str):
            out.append(f"{where}: note must be free text")
    return out


def check_labels(rows: list) -> list[str]:
    """A list names every draft, and each name once."""
    out = []
    seen: dict = {}
    for line, record in rows:
        label = record.get("label")
        if not isinstance(label, str) or not label:
            out.append(f"line {line}: no label — every draft of a list has one")
            continue
        if label in seen:
            out.append(f"line {line}: label {label!r} is already the draft on line {seen[label]}")
            continue
        seen[label] = line
    return out


def is_list(rows: list) -> bool:
    """A harvest note is a list when every record carries a label."""
    return bool(rows) and all(isinstance(r.get("label"), str) for _, r in rows)


def entered_labels(path: Path) -> dict:
    """label → statement id, for every draft an earlier Ingest from this list entered."""
    out: dict = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        match = ENTERED.match(line.strip())
        if not match:
            continue
        for pair in match.group("pairs").split(", "):
            found = PAIR.match(pair.strip())
            if found:
                out[found.group("label")] = found.group("id")
    return out


def entered_line(moment: str, pairs: list, answers_name: str, commit_hash: str | None) -> str:
    """The line an Ingest from a list appends below the list's block."""
    joined = ", ".join(f"{label} → {sid}" for label, sid in pairs)
    return f"entered {moment} · {joined} · answers {answers_name} · Dolt commit {commit_hash or 'none'}"


# --- the answers file -------------------------------------------------------


def answers_path(list_path: Path) -> Path:
    """Where the answers on a list lie: beside it, `<list stem>.answers.jsonl`."""
    list_path = Path(list_path)
    return list_path.with_name(list_path.stem + ANSWERS_SUFFIX)


def is_answers_file(path: Path) -> bool:
    return Path(path).name.endswith(ANSWERS_SUFFIX)


def read_statement_choices(record: dict) -> list[dict]:
    """Offer both similar statements and proposed supports for Owner to select.

    The existing answer key `similar` holds these selected statement ids.
    A support in the draft is a suggestion, never an implicit human mark.
    """
    choices = [dict(item) for item in record.get("similar") or [] if isinstance(item, dict)]
    offered = {item.get("id") for item in choices if isinstance(item.get("id"), str)}
    for sid in record.get("supports") or []:
        if isinstance(sid, str) and sid not in offered:
            choices.append({"id": sid, "note": "Als weiterer Beleg vorgeschlagen."})
            offered.add(sid)
    return choices


def check_answer(answer, drafts: dict) -> list[str]:
    """Every refusal one answer earns against the drafts of its list.

    `drafts` maps each label to its record.  A position outside the draft's
    Belege, or a similar statement the draft does not name, is refused: Owner
    answers on what the Werkbank showed him, and on nothing else.
    """
    if not isinstance(answer, dict):
        return ["an answer is one object"]
    out = []
    unknown = set(answer) - set(ANSWER_KEYS)
    if unknown:
        out.append("unknown keys " + ", ".join(sorted(unknown)))
    label = answer.get("label")
    record = drafts.get(label) if isinstance(label, str) else None
    if record is None:
        return out + [f"label {label!r} is no draft of this list"]
    if not isinstance(answer.get("enter"), bool):
        out.append(f"{label}: enter must be true or false")
    belege = answer.get("belege", [])
    count = len(record.get("belege") or [])
    if not isinstance(belege, list) or not all(
        isinstance(n, int) and not isinstance(n, bool) for n in belege
    ):
        out.append(f"{label}: belege must be a list of positions")
    else:
        for n in belege:
            if not 1 <= n <= count:
                out.append(f"{label}: Beleg {n} — the draft has {count}")
        if len(set(belege)) != len(belege):
            out.append(f"{label}: a Beleg is named twice")
    similar = answer.get("similar", [])
    offered = [item.get("id") for item in read_statement_choices(record)]
    if not isinstance(similar, list) or not all(isinstance(s, str) for s in similar):
        out.append(f"{label}: similar must be a list of statement ids")
    else:
        for sid in similar:
            if sid not in offered:
                out.append(f"{label}: {sid} is not among the draft's similar statements")
        if len(set(similar)) != len(similar):
            out.append(f"{label}: a similar statement is named twice")
    note = answer.get("note")
    if note is not None and not isinstance(note, str):
        out.append(f"{label}: note must be free text or null")
    wording = answer.get("wording")
    if "wording" in answer and (
        not isinstance(wording, int) or isinstance(wording, bool) or wording < 1
    ):
        out.append(f"{label}: wording must be the number of a Fassung, from 1")
    if "detached" in answer:
        detached = answer.get("detached")
        if not isinstance(detached, bool):
            out.append(f"{label}: detached must be true or false")
        elif detached:
            if not isinstance(record.get("alternative_of"), dict):
                out.append(f"{label}: only an alternative can be detached from its block")
            if answer.get("enter") is True:
                out.append(f"{label}: a detached alternative is not marked to enter")
            if belege or similar:
                out.append(f"{label}: a detached alternative carries no Beleg or similar marks")
    return out


def detached_labels(answers: dict) -> set:
    """The drafts Owner detached from their block: their latest answer says so."""
    return {
        label for label, answer in answers.items()
        if isinstance(answer, dict) and answer.get("detached") is True
    }


def read_answers(path: Path, drafts: dict) -> tuple[dict, list[str]]:
    """The latest answer per label, and every problem on the way.

    A missing file is no answer yet, not a problem.  The file is append-only:
    a later line for the same label replaces the earlier one here and nowhere
    else, so the file itself keeps every mark Owner made, in order.
    """
    path = Path(path)
    if not path.exists():
        return {}, []
    latest: dict = {}
    problems: list = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            answer = json.loads(line)
        except json.JSONDecodeError as error:
            problems.append(f"{path.name} line {number}: not JSON ({error})")
            continue
        found = check_answer(answer, drafts)
        if found:
            problems += [f"{path.name} line {number}: {p}" for p in found]
            continue
        latest[answer["label"]] = answer
    return latest, problems


def append_answer(path: Path, answer: dict, drafts: dict) -> dict:
    """Append one answer, checked first; the Werkbank's one write (L5)."""
    answer = dict(answer)
    answer.setdefault("belege", [])
    answer.setdefault("similar", [])
    answer.setdefault("note", None)
    if isinstance(answer.get("note"), str) and not answer["note"].strip():
        answer["note"] = None
    answer["at"] = stamp_now()
    problems = check_answer(answer, drafts)
    if problems:
        raise StoreError("; ".join(problems))
    ordered = {
        key: answer[key]
        for key in ANSWER_KEYS
        if key not in ANSWER_OPTIONAL or key in answer
    }
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(ordered, ensure_ascii=False) + "\n")
    return ordered


def append_answers(path: Path, answers: list, drafts: dict) -> list:
    """Append a block's answers together: all checked first, then one write."""
    ready = []
    for answer in answers:
        answer = dict(answer)
        answer.setdefault("belege", [])
        answer.setdefault("similar", [])
        answer.setdefault("note", None)
        if isinstance(answer.get("note"), str) and not answer["note"].strip():
            answer["note"] = None
        answer["at"] = stamp_now()
        problems = check_answer(answer, drafts)
        if problems:
            raise StoreError("; ".join(problems))
        ready.append({
            key: answer[key] for key in ANSWER_KEYS
            if key not in ANSWER_OPTIONAL or key in answer
        })
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(a, ensure_ascii=False) + "\n" for a in ready))
    return ready


def read_answers_for_list(list_path: Path, drafts: dict) -> tuple[dict, list[str]]:
    """Latest marks, including pending notes from partially applied answers.

    Applied answer files remain the original record. Their pending answers
    are read through the list's entry footer; a new current answer supersedes
    an old one. Nothing is copied or rewritten. Callers decide which drafts
    are entered, replaced or closed before they offer or apply an answer.
    """
    list_path = Path(list_path)
    latest, problems = {}, []
    history = list_path.parent.parent / "harvested"
    seen = set()
    for line in list_path.read_text(encoding="utf-8").splitlines():
        match = ENTERED.fullmatch(line.strip())
        if not match:
            continue
        name = match["answers"]
        if name in seen:
            continue
        if name.startswith(".") or "/" in name or "\\" in name:
            problems.append("the list references an invalid archived answers name")
            continue
        seen.add(name)
        path = history / name
        if path.is_symlink():
            problems.append("archived answers must not be read through a symlink")
            continue
        if not path.is_file():
            problems.append(f"referenced archived answers {name!r} are missing or not a regular file")
            continue
        answers, found = read_answers(path, drafts)
        latest.update(answers)
        problems.extend(found)
    path = answers_path(list_path)
    if path.is_symlink():
        problems.append("current answers must not be read through a symlink")
    else:
        answers, found = read_answers(path, drafts)
        latest.update(answers)
        problems.extend(found)
    return latest, problems


# --- from answers to ingestion records --------------------------------------


BLOCK_KEYS = ("belege", "similar", "note")


def block_roots(rows: list, entered: dict, detached=()) -> dict:
    """label → the original whose block it stands in, for every open alternative.

    `rows` are the list's active drafts (neither replaced nor closed).  The
    root is the topmost open draft up the chain of `alternative_of`; an
    alternative whose original has entered or is no longer active stands
    alone and is its own root.  So does a `detached` alternative, and the
    chain does not run through one.
    """
    detached = set(detached)
    records = {r.get("label"): r for _, r in rows}
    open_labels = {label for label in records if label not in entered and label not in detached}
    roots = {}
    for label in open_labels:
        root, seen = label, {label}
        while True:
            made = records[root].get("alternative_of")
            parent = made.get("label") if isinstance(made, dict) else None
            if parent not in open_labels or parent in seen:
                break
            root = parent
            seen.add(root)
        if root != label:
            roots[label] = root
    return roots


def block_answers(rows: list, answers: dict, entered: dict) -> tuple[dict, dict]:
    """The answers as they count: an alternative's block marks from its original.

    Returns (answers, marks_from).  An alternative with an answer of its own
    keeps its mark to enter and its Fassung; its Beleg marks, similar marks
    and note are its root original's latest answer, where that exists.
    `marks_from` names the root for every alternative this applies to.  A
    detached alternative keeps its own answer: its own note and no marks.
    """
    out = dict(answers)
    marks_from = {}
    for label, root in block_roots(rows, entered, detached_labels(answers)).items():
        own, theirs = answers.get(label), answers.get(root)
        if own is None or theirs is None:
            continue
        out[label] = {**own, **{key: theirs.get(key) for key in BLOCK_KEYS}}
        marks_from[label] = root
    return out, marks_from


def lapsed_labels(rows: list, answers: dict, entered: dict, wordings: dict | None) -> list:
    """The drafts whose mark to enter lapsed after an agent's later Fassung."""
    from .waiting_wordings import mark_lapsed

    return [
        record.get("label")
        for _, record in rows
        if record.get("label") not in entered
        and mark_lapsed(answers.get(record.get("label")), (wordings or {}).get(record.get("label")))
    ]


def rows_for_entry(
    rows: list, answers: dict, entered: dict, list_name: str, wordings: dict | None = None
) -> tuple[list, dict, list]:
    """The ingestion records Owner's answers make of a list.

    Returns (rows, notes, pairs): the (line, record) pairs to ingest in the
    list's order, Owner's note per line, and (label, line) for each of them.  A
    draft enters in its latest Fassung (`wordings`: label → its later
    Fassungen, door/waiting_wordings.py), with the Belege Owner marked and
    nothing else, its marked similar statements as supports links, as Owner's
    sentence whoever drafted it (L2 "Author of the sentence"), and an origin
    naming the list, the draft and the Fassung.  Drafts he did not mark,
    drafts whose mark to enter lapsed, detached alternatives, and drafts an
    earlier say-so already entered, are left out.
    """
    from .waiting_wordings import current, mark_lapsed

    wordings = wordings or {}
    answers, _ = block_answers(rows, answers, entered)
    out, notes, pairs = [], {}, []
    for line, record in rows:
        label = record.get("label")
        answer = answers.get(label)
        if answer is None or not answer.get("enter") or label in entered:
            continue
        if answer.get("detached") is True:  # never enters as it stands
            continue
        if mark_lapsed(answer, wordings.get(label)):
            continue
        latest = current(record, wordings.get(label))
        given = {
            k: v for k, v in record.items() if k not in LIST_KEYS + LIST_OPTIONAL_KEYS
        }
        given["text"] = latest["text"]
        if "text_lang" in record or latest["text_lang"] != "de":
            given["text_lang"] = latest["text_lang"]
        given.pop("supports", None)
        belege = record.get("belege") or []
        given["belege"] = [belege[n - 1] for n in answer.get("belege") or []]
        derived = set(record.get("derived_from") or [])
        supports = [sid for sid in answer.get("similar") or [] if sid not in derived]
        if supports:
            given["supports"] = supports
        given["statement_author"] = store_module.owner_token()
        origin = f"list {list_name}, draft {label}, Fassung {latest['wording']}"
        if isinstance(record.get("origin"), str) and record["origin"].strip():
            origin = f"{record['origin'].strip()}; {origin}"
        given["origin"] = origin
        out.append((line, given))
        notes[line] = answer.get("note")
        pairs.append((label, line))
    return out, notes, pairs
