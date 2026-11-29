"""domains — what a store is for, and the vocabularies a new store starts with.

Which act this realizes: none.  A domain variant (Contract F, F.5; L2 "Owner
and domain variant", approved 2026-10-12) is fixed when a store is made: the
template beside this module becomes the new store's `schema.json`, and its
vocabularies narrow the door's schema (door/schema.sql) before it is applied.

  research   today's store: the template is Owner's `schema.json` as it stands,
             and schema.sql is applied exactly as it always was.
  legal      a statement is its wording and its Belege, nothing else.  The
             tables stay the same, so every read and write of the door is one
             code path; two checks narrow: the kind column admits only NULL,
             and a statement link is only `supports`, the statement Beleg.

Existing stores keep the checks they were made with; nothing here migrates
one.  The variant comes from the command line, else the profile's
domain.variant, else `research` (F.3.1).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import profile
from .store import StoreError

RESEARCH = "research"
LEGAL = "legal"
VARIANTS = (RESEARCH, LEGAL)

TEMPLATES = Path(__file__).resolve().with_name("domains")

# The two checks a template narrows, as schema.sql writes them.  Each must be
# found exactly once, so a schema.sql that drifted is refused, never half-done.
KIND_CHECK = re.compile(
    r"(CONSTRAINT `statements_kind_vocab` CHECK \(\n\s*)"
    r"`kind` IS NULL OR `kind` IN\s*\([^)]*\)"
)
LINK_CHECK = re.compile(
    r"(CONSTRAINT `statement_links_type_vocab` CHECK \(\n\s*)"
    r"`type` IN \([^)]*\)"
)


def variant(given: str | None = None) -> str:
    """The variant: `given` (a flag), else the profile's domain.variant."""
    found = given if given is not None else profile.domain_variant()
    if found not in VARIANTS:
        raise profile.ProfileError(
            f"domain.variant in {profile.profile_path()} must be one of "
            f"{', '.join(VARIANTS)}, not {found!r}"
        )
    return found


def of_store(root: Path) -> str:
    """The variant a store was made for: its schema.json's `domain`, else research."""
    try:
        found = json.loads((Path(root) / "schema.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return RESEARCH
    except (OSError, json.JSONDecodeError) as error:
        raise StoreError(f"{Path(root) / 'schema.json'}: {error}") from error
    return (found.get("domain") or RESEARCH) if isinstance(found, dict) else RESEARCH


def template_path(name: str) -> Path:
    return TEMPLATES / f"{variant(name)}.schema.json"


def template_text(name: str) -> str:
    """The template as it stands, byte for byte: it becomes the store's schema.json."""
    return template_path(name).read_text(encoding="utf-8")


def template(name: str) -> dict:
    return json.loads(template_text(name))


def vocabulary(schema: dict, name: str) -> list:
    """One closed vocabulary of the statement record, as a list of strings."""
    try:
        values = schema["record_types"]["statement"]["vocab"][name]["values"]
    except (KeyError, TypeError) as error:
        raise StoreError(f"the schema has no statement vocabulary {name!r}") from error
    return [value for value in values if isinstance(value, str)]


def sql_list(values: list) -> str:
    return "(" + ", ".join("'" + value.replace("'", "''") + "'" for value in values) + ")"


def narrow(sql: str, schema: dict) -> str:
    """schema.sql with its kind and link checks taken from `schema`'s vocabularies.

    An empty kind vocabulary leaves `kind IS NULL` alone: the column stays,
    and no value can be written into it.
    """
    kinds = vocabulary(schema, "kind")
    kind_clause = (
        "`kind` IS NULL OR `kind` IN " + sql_list(kinds) if kinds else "`kind` IS NULL"
    )
    links = vocabulary(schema, "statement_link_type")
    if not links:
        raise StoreError("a store needs at least one statement link type")
    out = sql
    for pattern, clause in ((KIND_CHECK, kind_clause), (LINK_CHECK, "`type` IN " + sql_list(links))):
        out, found = pattern.subn(lambda match: match.group(1) + clause, out)
        if found != 1:
            raise StoreError(
                f"door/schema.sql: expected one check matching {pattern.pattern!r}, "
                f"found {found}; the template cannot narrow it"
            )
    return out
