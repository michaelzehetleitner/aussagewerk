"""instructions — the door says how it is used.

Which act this realizes: none.  The brief beside this module (BRIEF.md) is
what an agent reads once per session before the first call, as the
Belegwerk's door hands out its brief through instructions().  It draws on
the public system-description pages and adds nothing they do not say; where they
disagree, they win.  A section name prints that section alone.

The brief is the domain variant's (door/domains.py): BRIEF.md for research,
BRIEF_LEGAL.md, in German, for legal (approved 2026-10-12).  --variant,
else the profile's domain.variant, else research.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from . import domains
from .store import StoreError

BRIEF_PATH = Path(__file__).with_name("BRIEF.md")
BRIEF_PATHS = {
    domains.RESEARCH: BRIEF_PATH,
    domains.LEGAL: Path(__file__).with_name("BRIEF_LEGAL.md"),
}
HELP = "the brief: how an agent uses the door, read once before the first call"
DESCRIPTION = """\
Print the door's brief: how to ask (the four modes, both languages), what is
read, what is written and by whom, what counts as evidence.  Read it once per
session before the first call.  --section prints one part.
"""


def brief(variant: str | None = None) -> str:
    return BRIEF_PATHS[domains.variant(variant)].read_text(encoding="utf-8")


def sections(variant: str | None = None) -> dict[str, str]:
    """The brief's parts by their heading, the header line under 'version'."""
    text = brief(variant)
    parts = re.split(r"^## (\w+)\n", text, flags=re.MULTILINE)
    out = {"version": parts[0].strip()}
    for name, body in zip(parts[1::2], parts[2::2]):
        out[name] = body.strip()
    return out


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "instructions",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--section", help="one part of the brief by its heading")
    parser.add_argument(
        "--variant",
        choices=domains.VARIANTS,
        default=None,
        help="the domain variant's brief (default: the profile's domain.variant, else research)",
    )
    parser.set_defaults(handler=run)


def run(args) -> int:
    variant = getattr(args, "variant", None)
    if args.section is None:
        print(brief(variant), end="")
        return 0
    parts = sections(variant)
    if args.section not in parts:
        raise StoreError(
            f"no section {args.section!r} in the brief; the sections are: "
            + ", ".join(parts)
        )
    print(parts[args.section])
    return 0
