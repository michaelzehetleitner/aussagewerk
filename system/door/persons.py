"""persons — who may act at a store's door: its owner and its co-authors.

L2 "Co-author", L5 "Co-authors", L6 "The persons of a store" (approved
2026-10-12).  A store made by `create` keeps its list
in `persons.json` at its root::

    {"persons": [
      {"token": "owner", "name": "…", "email": "…", "role": "owner"},
      {"token": "zed",   "name": "…", "email": "…", "role": "co-author"}]}

A file of its own: schema.json holds shapes and allowed values only.  A store
WITHOUT the file is exactly as before: the profile's owner is the only person,
the door signs as it always did, and nothing reads differently.

Who acts: the profile's owner, unless `--as TOKEN` (door/cli.py) names
another person of the list.  `acting_token()` is what store.owner_token()
returns, so every place that writes "the person at the door" writes the
acting token.  The context is one per process: the command line sets it for
one command, the Werkbank for its life (as the owner).
"""

from __future__ import annotations

import json
from pathlib import Path

from . import profile

FILE = "persons.json"
OWNER, CO_AUTHOR = "owner", "co-author"
ROLES = (OWNER, CO_AUTHOR)
# Values the person columns hold that are no person.
RESERVED = ("agent", "llm", "extraction")


class PersonsError(profile.ProfileError):
    """The store's list of persons cannot be read, or the person acting is not on it."""


_context: dict = {"root": None, "acting": None}


# --- the list ----------------------------------------------------------------


def problems(entries) -> list[str]:
    """Every reason the list is not a list of persons, named at once."""
    if not isinstance(entries, list) or not entries:
        return ["persons must be a non-empty list"]
    out, seen = [], set()
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            out.append(f"person {number}: must be an object")
            continue
        token = entry.get("token")
        if not isinstance(token, str) or not profile.OWNER_TOKEN.match(token) or token in RESERVED:
            out.append(f"person {number}: token {token!r} must be 1–12 lower-case letters, "
                       f"digits or _, and none of {', '.join(RESERVED)}")
        elif token in seen:
            out.append(f"person {number}: token {token!r} twice")
        seen.add(token)
        if not isinstance(entry.get("name"), str) or not entry["name"].strip():
            out.append(f"person {number}: name is missing")
        if not isinstance(entry.get("email"), str) or not profile.EMAIL.match(entry["email"]):
            out.append(f"person {number}: email {entry.get('email')!r} is not an e-mail address")
        if entry.get("role") not in ROLES:
            out.append(f"person {number}: role must be one of {', '.join(ROLES)}")
    if sum(isinstance(e, dict) and e.get("role") == OWNER for e in entries) != 1:
        out.append("persons: exactly one has the role owner")
    return out


def load(root) -> list[dict] | None:
    """The store's persons, or None when the store keeps no list."""
    path = Path(root) / FILE
    if not path.is_file():
        return None
    try:
        entries = json.loads(path.read_text(encoding="utf-8")).get("persons")
    except (OSError, json.JSONDecodeError, AttributeError) as error:
        raise PersonsError(f"{path}: {error}") from error
    found = problems(entries)
    if found:
        raise PersonsError(f"{path}: " + "; ".join(found))
    return entries


def parse_co_author(text: str) -> dict:
    """`TOKEN:NAME:EMAIL` from the command line; the name may hold colons."""
    token, _, rest = text.partition(":")
    name, _, email = rest.rpartition(":")
    return {"token": token.strip(), "name": name.strip(), "email": email.strip(), "role": CO_AUTHOR}


def for_new_store(co_authors=()) -> list[dict]:
    """The profile's person as owner, then each co-author; refused when not a list."""
    entries = [{
        "token": profile.owner_token(), "name": profile.person_name(),
        "email": profile.person_email(), "role": OWNER,
    }] + [parse_co_author(text) for text in co_authors]
    found = problems(entries)
    if found:
        raise PersonsError("; ".join(found))
    return entries


def dump(entries: list[dict]) -> str:
    return json.dumps({"persons": entries}, ensure_ascii=False, indent=1) + "\n"


# --- who acts ----------------------------------------------------------------


def use(root=None, acting: str | None = None) -> None:
    """The store and the person this process acts for; `acting` is checked at once."""
    _context["root"] = Path(root) if root is not None else None
    _context["acting"] = acting
    if acting is not None and root is not None:
        person(root)


def reset() -> None:
    use(None, None)


def acting_token() -> str:
    return _context["acting"] or profile.owner_token()


def person(root) -> dict | None:
    """The acting person on `root`'s list, or None when it keeps none.

    Refused when the acting token is not on the list, or, on a store without
    one, is not the profile's owner token: nobody else acts there.
    """
    token, listed = acting_token(), load(root)
    if listed is None:
        if token != profile.owner_token():
            raise PersonsError(
                f"--as {token}: {Path(root) / FILE} does not exist, so the profile's owner "
                f"token {profile.owner_token()!r} is the only person on this store"
            )
        return None
    for entry in listed:
        if entry["token"] == token:
            return entry
    raise PersonsError(
        f"--as {token}: not a person of {Path(root) / FILE} ("
        + ", ".join(entry["token"] for entry in listed) + ")"
    )


def signature(entry: dict) -> str:
    return f"{entry['name']} <{entry['email']}>"


# --- how the reads name them -------------------------------------------------


def current() -> list[dict] | None:
    """The persons of the store this process reads, or None (no context, no list)."""
    root = _context["root"]
    return load(root) if root is not None else None


def names() -> dict | None:
    """token -> name for the store this process reads, or None without a list."""
    listed = current()
    return None if listed is None else {entry["token"]: entry["name"] for entry in listed}


def by_words(token) -> str | None:
    """`von dir` for the profile's owner, `von NAME` for another person; None without a list."""
    known = names()
    if known is None or token not in known:
        return None
    return "von dir" if token == profile.owner_token() else f"von {known[token]}"
