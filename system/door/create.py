"""create — a new, empty store for the profile's owner and domain variant.

Which act this realizes: none of L4's acts on a store.  Making a store is a
development act (L4 rule 3): it changes the system, not the state of any
store.  L6 "A new store" (approved 2026-10-12) says what
it makes; the variant's template is door/domains.py's.

What it makes under the store root (--store, else the profile's
paths.aussagewerk_store)::

  schema.json     the variant's template, byte for byte
  persons.json    the profile's person as owner and each --co-author
                  (door/persons.py); every person's token in the checks
  db/             the Dolt database: door/schema.sql with the owner token and
                  the variant's checks, one commit signed with person.email
  waiting/ harvested/ checks/   empty
  .gitignore      db/ and the read-side index stay out of git
  aussagewerk.sql the SQL dump, committed into the store's own git repository,
                  where the door commits it again after every act

It never writes into a folder that holds anything, and it asks the profile for
person.name, person.email and person.owner_token before it writes a byte.
Dry run by default; --write makes the store.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from . import domains, import_files, persons
from . import store as store_module
from .profile import ProfileError
from .store import StoreError, write_atomic

FOLDERS = ("waiting", "harvested", "checks")
GITIGNORE = "db/\nindex.sqlite\n*.tmp.sql\n"


def commit_message(variant: str, owner: str) -> str:
    return f"create: new empty store · domain {variant} · owner token {owner}"


def refusals_for(root: Path, co_authors=()) -> list[str]:
    """Every reason not to make a store here, named at once."""
    out = []
    try:
        persons.for_new_store(co_authors)
    except ProfileError as error:
        out.append(str(error))
    if root.exists() and not root.is_dir():
        out.append(f"{root} is not a folder")
    elif root.is_dir() and any(root.iterdir()):
        out.append(f"{root} is not empty — create makes a store only in an empty or absent folder")
    for ask in (store_module.owner_name, store_module.dolt_email, store_module.owner_token):
        try:
            ask()
        except StoreError as error:
            out.append(str(error))
    return out


def make(root: Path, variant: str, co_authors=()) -> dict:
    """Make the store: files, database and its commit, then the git repository."""
    owner, email = store_module.owner_token(), store_module.dolt_email()
    message = commit_message(variant, owner)
    people = persons.for_new_store(co_authors)
    sql = import_files.schema_sql(variant, [person["token"] for person in people])
    root.mkdir(parents=True, exist_ok=True)
    write_atomic(root / "schema.json", domains.template_text(variant))
    write_atomic(root / persons.FILE, persons.dump(people))
    write_atomic(root / ".gitignore", GITIGNORE)
    for name in FOLDERS:
        (root / name).mkdir(exist_ok=True)

    store_module.database_dir(root).mkdir()
    store_module.dolt(root, ["init", "--name", store_module.DOLT_NAME, "--email", email])
    store_module.dolt_script(root, sql)
    store_module.dolt(root, ["add", "-A"])
    store_module.dolt(root, ["commit", "-m", message, "--author", store_module.dolt_author(root)])
    head = store_module.dolt_head(root)

    # The store's own repository.  Its identity is the door's, at the
    # profile's address, so the door's dump commits work on a machine whose
    # git has no user configured.
    store_module.git(root, ["init", "-q"])
    store_module.git(root, ["config", "user.name", store_module.DOLT_NAME])
    store_module.git(root, ["config", "user.email", email])
    dump = store_module.write_dump(root)
    store_module.git(
        root, ["add", "--", ".gitignore", "schema.json", persons.FILE, store_module.DUMP_FILE]
    )
    store_module.git(
        root, ["commit", "-q", "-m", message, "--author", store_module.dolt_author(root)]
    )
    commit = store_module.git(root, ["rev-parse", "--short", "HEAD"]).stdout.strip()
    return {"head": head, "dump": dump, "git_commit": commit, "message": message}


def run(args) -> int:
    root = Path(args.store).expanduser()
    try:
        variant = domains.variant(args.variant)
    except ProfileError as error:
        raise StoreError(str(error)) from error
    print(f"create · {root} · domain {variant} · " + ("WRITE" if args.write else "dry run"))
    co_authors = args.co_author or []
    refusals = refusals_for(root, co_authors)
    if refusals:
        for refusal in refusals:
            print(f"  refused: {refusal}")
        print("\nNothing was made.")
        return 1

    owner = store_module.owner_token()
    kinds = domains.vocabulary(domains.template(variant), "kind")
    links = domains.vocabulary(domains.template(variant), "statement_link_type")
    people = persons.for_new_store(co_authors)
    print(f"  owner         {people[0]['name']} · token {owner} · signs {persons.signature(people[0])}")
    for person in people[1:]:
        print(f"  co-author     {person['name']} · token {person['token']} · {person['email']}")
    print(f"  schema.json   the {variant} template ({domains.template_path(variant).name})")
    print("  kinds         " + (", ".join(kinds) if kinds else "none — the kind column admits only NULL"))
    print("  links         " + ", ".join(links))
    print(f"  db/           door/schema.sql, one commit: {commit_message(variant, owner)}")
    print(f"  git           the folder its own repository; {store_module.DUMP_FILE} committed")
    if not args.write:
        print("\nDRY RUN — nothing made. Re-run with --write to make the store.")
        return 0

    try:
        made = make(root, variant, co_authors)
    except StoreError as error:
        raise StoreError(
            f"{error}\n{root} may now hold a partial store; remove it before trying again"
        ) from error
    print(
        f"\nmade. Dolt {(made['head'].get('commit_hash') or '?')[:12]} · "
        f"git {made['git_commit']} · dump {made['dump']['bytes'] / 1024:.1f} KiB"
    )
    print(f"no backup remote yet: `aussagewerk --store {root} backup --init PATH` adds one")
    return 0


HELP = "make a new, empty store for the profile's owner and domain variant (a development act)"

DESCRIPTION = """\
Make a new, empty store: its schema.json from the domain variant's template,
its Dolt database with the door's schema (the profile's owner token in every
check, the variant's kinds and link types) and one commit, the empty waiting
room, harvested and checks folders, and the folder as its own git repository
with the SQL dump committed.

The variant is --variant, else the profile's domain.variant, else research.
research: today's vocabularies and checks.  legal: a statement is its wording
and its Belege; no kind, and the only link is supports, a statement Beleg.

persons.json names who may act at the door: the profile's person as owner
and each --co-author TOKEN:NAME:EMAIL; every token goes into the checks.

Needs person.name, person.email and person.owner_token from the profile.
Never writes into a folder that holds anything.  Dry run by default.
"""


def register(subparsers) -> None:
    """Add the create command to the door's command line."""
    parser = subparsers.add_parser(
        "create",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--variant",
        choices=domains.VARIANTS,
        default=None,
        help="the domain variant (default: the profile's domain.variant, else research)",
    )
    parser.add_argument(
        "--co-author",
        action="append",
        metavar="TOKEN:NAME:EMAIL",
        help="a co-author who may act at this store's door with --as TOKEN; repeatable",
    )
    parser.add_argument("--write", action="store_true", help="make the store; dry run otherwise")
    parser.set_defaults(handler=run)
