"""backup — the two copies of the store, on Owner's decision of 2026-09-02.

Which act this realizes: none.  A backup changes no record and decides
nothing; it copies what the acts have already written.  L6 says the store is
its own history and "a copy of it or a push to a backup remote is the backup",
and Owner named the two copies:

  1. a plain SQL dump of the database, `<store root>/aussagewerk.sql`, written
     into the repository and committed, so GitHub carries the content;
  2. the database's own history, pushed to a Dolt remote in an owner-configured local backup folder.

Both run by themselves after every act (`store.after_act`, called at the end
of `store.dolt_act`).  This command is the same three steps on request, plus
`--status`, which only looks, and `--init PATH`, which names the remote once.

Neither copy is authority.  The database in `<root>/db` is where every fact
lives (L6); git is not part of the design.  Nothing reads the dump back into
the store, and nothing here writes into the database.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import store as store_module
from .store import StoreError


def require_database(root: Path) -> None:
    """A store whose facts are still in the phase-1 files has nothing to back up."""
    if not store_module.has_database(root):
        raise StoreError(
            f"no database at {store_module.database_dir(root)} — this store is still the "
            "phase-1 files, and git already carries those. The backup is of the database."
        )


def status(root: Path) -> list[str]:
    """What the two copies stand at.  Writes nothing, in the store or outside it."""
    lines = [f"backup · store {root}"]
    dump = store_module.dump_file(root)

    if not dump.is_file():
        lines.append(f"  dump    {store_module.DUMP_FILE} — not there yet; the next act writes it")
    else:
        have = dump.read_bytes()
        fresh = store_module.dump_of_working_set(root)
        current = "current" if have == fresh else "STALE — the working set has moved past it"
        lines.append(
            f"  dump    {store_module.DUMP_FILE} · {len(have) / 1024:.1f} KiB · {current}"
        )
        top = store_module.git_repository(root)
        if top is None:
            lines.append("  git     the store is not inside a git repository — nothing is committed")
        else:
            relative = str(dump.resolve().relative_to(top))
            dirty = store_module.git(top, ["status", "--porcelain", "--", relative]).stdout.strip()
            lines.append(f"  git     {top}")
            lines.append(
                f"          {relative} · "
                + (f"not committed yet ({dirty.split()[0]})" if dirty else "committed as it stands")
            )

    branch = store_module.current_branch(root)
    head = store_module.dolt_head(root)
    lines.append(
        f"  local   {branch} · {(head.get('commit_hash') or '')[:12]} · "
        f"{head.get('date') or ''} · {head.get('message') or ''}"
    )

    remote = store_module.backup_remote(root)
    if remote is None:
        lines.append(
            f"  remote  none — no remote named {store_module.BACKUP_REMOTE!r}; "
            "`aussagewerk backup --init PATH` adds one"
        )
        return lines

    lines.append(f"  remote  {remote['name']} · {remote['url']}")
    url = remote["url"]
    if url.startswith("file://"):
        where = Path(url[len("file://"):])
        lines.append(
            "          "
            + (f"the path is there: {where}" if where.is_dir() else f"THE PATH IS NOT THERE: {where}")
        )
    there = store_module.remote_head(root, branch)
    if not there:
        lines.append("          nothing pushed yet on this branch")
    else:
        lines.append(
            f"          as last pushed: {(there.get('hash') or '')[:12]} · "
            f"{there.get('latest_commit_date') or ''} · "
            f"{there.get('latest_commit_message') or ''}"
        )
        if there.get("hash") and head.get("commit_hash"):
            lines.append(
                "          "
                + (
                    "the remote has the local head"
                    if there["hash"] == head["commit_hash"]
                    else "the local head is NOT on the remote — run `aussagewerk backup`"
                )
            )
    return lines


def init(root: Path, path: str) -> list[str]:
    """Name the remote `backup` at `file://<path>`, once.

    Refuses a remote of that name pointing somewhere else: two backup
    locations, one name, is how a backup quietly stops being one.  The same URL
    again is not an error — it is the same remote.
    """
    url = store_module.remote_url(path)
    have = store_module.backup_remote(root)
    if have is not None and have["url"] != url:
        raise StoreError(
            f"this store already has a remote named {store_module.BACKUP_REMOTE!r} at "
            f"{have['url']}, and --init would point it at {url}. Remove it with "
            f"`dolt remote remove {store_module.BACKUP_REMOTE}` in {store_module.database_dir(root)} "
            "if that is what you want."
        )
    where = Path(path).expanduser()
    where.mkdir(parents=True, exist_ok=True)
    lines = [f"backup · remote {store_module.BACKUP_REMOTE} · {url}"]
    if have is None:
        store_module.dolt(root, ["remote", "add", store_module.BACKUP_REMOTE, url])
        lines.append(f"  added · the directory is {where}")
    else:
        lines.append(f"  already there, at the same URL · the directory is {where}")
    return lines


def run(args) -> int:
    """Look, or name the remote, or make the backup now.

    `--status` writes nothing at all: it dumps the working set into the
    system's temporary directory to compare, never into the store.
    """
    root = Path(args.store)
    require_database(root)

    if args.status:
        for line in status(root):
            print(line)
        return 0

    message = "backup on request"
    if args.init:
        for line in init(root, args.init):
            print(line)
        message = "backup init"

    # On request the report IS the command's output, so it goes to stdout;
    # after an act it goes to stderr, where it cannot get into a --json run.
    report = store_module.after_act(root, message, out=sys.stdout)
    failed = [name for name in ("dump", "git", "push") if not report[name].get("ok")]
    return 1 if failed else 0


HELP = "the SQL dump and the push to the backup remote (L6: a copy is the backup)"
DESCRIPTION = """\
The store's two backups, on request.  Both run by themselves after every act;
this command is the same three steps once more, from the command line.

  the dump   `<store root>/aussagewerk.sql`, a plain SQL dump of the database,
             committed to the repository so GitHub carries the content
  the push   the database's own history, to the Dolt remote named `backup`

--status only looks and writes nothing.  --init PATH names the remote at
file://PATH, creating the directory if it is not there, and then makes one
backup.  Neither copy is authority: the database is (L6).

After an act the same report goes to stderr, so a --json run's stdout stays
JSON; run as this command it is the output and goes to stdout.
"""


def register(subparsers) -> None:
    """Add the backup command to the door's command line."""
    parser = subparsers.add_parser(
        "backup",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    what = parser.add_mutually_exclusive_group()
    what.add_argument(
        "--status",
        action="store_true",
        help="show what the dump and the remote stand at; writes nothing",
    )
    what.add_argument(
        "--init",
        metavar="PATH",
        help="name the remote `backup` at file://PATH, then back up once",
    )
    parser.set_defaults(handler=run)
