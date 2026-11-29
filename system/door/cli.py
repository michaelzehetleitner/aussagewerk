"""The command line of the door.

L6: the door is a command the agent or Owner runs; later the same functions as
MCP verbs.  This module knows nothing about any single command.  It owns the
program, the store option and the exit codes; every command owns its own
words, its own arguments and its own handler and registers them itself.

COMMANDS is the order the commands appear in --help: reads and the small
statement/segmentation verbs stand in front of the loop, the read by document
(belege_in_doc, the command word `belege`) last among them; then the read of
the waiting room, which is what Ingest reads from; the loop (L4) is
Ingest, Select, Rule — the annotator's, not ours — Apply; origin completion
and the Beleg verb sit after Ingest, both being later work on a record already
in the store.  A name in the tuple
whose module is not written yet is skipped without a word, so the door works
while the rest is being built.  A module that IS there is imported for real:
an error inside it is never swallowed.

Exit codes: 0 answered, 1 the store or the given values are not usable,
2 the command line itself was wrong (argparse).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import sys
from pathlib import Path

from . import persons
from .profile import ProfileError
from .store import StoreError, default_store_root

COMMANDS = (
    "instructions",
    "ask",
    "index",
    "derivation",
    "chains",
    "segmentations",
    "notes",
    "statement",
    "belege_in_doc",
    "waiting",
    "ingest",
    "origin",
    "beleg",
    "link",
    "select",
    "apply",
    "create",
    "import_files",
    "backup",
)

DESCRIPTION = """\
The door of the Aussagewerk: the one way anything is read from or written
into the store (L4, L5).  Every act and every read crosses here.
"""


def load_command(name: str, package: str | None = None):
    """The command module `name`, or None when it does not exist yet.

    find_spec only looks; it does not run the module.  So a name nobody has
    written yet comes back as None and is skipped silently, while a module
    that is there is imported normally and any error inside it is raised.
    """
    package = package or __package__
    full = f"{package}.{name}"
    if importlib.util.find_spec(full) is None:
        return None
    return importlib.import_module(full)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aussagewerk",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--store",
        type=Path,
        default=None,
        help="the store root; every path inside a store is relative to it "
        "(default: $AUSSAGEWERK_STORE, else paths.aussagewerk_store in the profile "
        "<data>/profile.toml, Contract F)",
    )
    parser.add_argument(
        "--as",
        dest="acting",
        metavar="TOKEN",
        default=None,
        help="the person acting at the door, from the store's persons.json "
        "(default: the profile's person.owner_token); their token is written as "
        "the author and their name and e-mail sign the commits",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in COMMANDS:
        module = load_command(name)
        if module is None:
            continue  # not written yet
        register = getattr(module, "register", None)
        if register is None:
            raise RuntimeError(
                f"door/{name}.py has no register(subparsers): a command module adds "
                f"its own subparser and calls set_defaults(handler=...)"
            )
        register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        # Who acts is known before the commands register: their --by choices
        # name the person at the door (door/persons.py).
        early = argparse.ArgumentParser(add_help=False)
        early.add_argument("--as", dest="acting", default=None)
        persons.use(None, early.parse_known_args(argv)[0].acting)
        parser = build_parser()
        args = parser.parse_args(argv)
        if args.store is None:
            args.store = default_store_root()
        persons.use(args.store, args.acting)
        return args.handler(args)
    except (StoreError, ProfileError) as error:
        print(f"aussagewerk: {error}", file=sys.stderr)
        return 1
    except BrokenPipeError:  # piped into head, and that is fine
        return 0
    finally:
        persons.reset()
