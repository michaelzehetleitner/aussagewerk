"""derivation — read a statement's premises through the door.

This is a read, not an act (L4).  It follows the ``derived_from`` links that
are already on a derived statement and makes their premise tree inspectable:
the conclusion, each premise, its own recorded Belege, and the next step down.
It never asks the Belegwerk again.  A shown verification block is therefore
the one stored when that Beleg entered, not a claim about a fresh check.

Every node is the full statement object of door/presenter.py, the same one
`ask` and `statement show` return; this verb only chooses the direction (the
premises, outgoing derived_from) and the depth.  At --depth 0 the answer is
exactly that of `statement show <id>`.
"""

from __future__ import annotations

import argparse

from . import presenter
from . import store as store_module
from .store import Store

# Kept importable from here; the value check lives with the presenter.
nonnegative_depth = presenter.nonnegative_depth


HELP = "read a statement's derivation and its premises"
DESCRIPTION = """\
Read one statement and the statements it was derived from.  The id is exact:
this is not a word search.  --depth 1 includes its immediate premises; --depth
2 includes their premises; --depth 0 shows only the requested statement, the
same answer as `statement show <id>`.

Every node is a full statement object: its current wording verbatim as stored,
current status, derivation text, its best segmentation (a draft stays marked
draft), its terms with their labels, its own recorded Belege, every
statement an explicit stored link names, as a compact preview read from this
statement's side, and its whole chain.  The Belege
retain the document, printed-page, and stored-verification information they
already carry.  This command does not call the Belegwerk, so it does not
freshly verify them.

Shared premises are emitted once; every followed link is an edge.  Cycles,
dangling premise ids, and parked or rejected statements remain visible so an
older record can be read without being changed.

The act: none.  Reading the store changes nothing (L4).
"""


def build_graph(store: Store, root_id: str, depth: int) -> dict:
    """The finite, de-duplicated premise answer rooted at ``root_id``.

    A node list plus explicit directed edges rather than a copied tree: a
    shared premise appears once, and a cycle is recorded as an edge rather
    than followed forever.  Nodes at the requested boundary still name their
    premises, as previews.
    """
    return presenter.statement_answer(store, root_id, depth, presenter.follow_premises)


def premises(node: dict) -> list[str]:
    """The ids a node was derived from, in the order its derivation names them."""
    return [link["id"] for link in node["links"] if presenter.follow_premises(link)]


def render(graph: dict, full: bool) -> list[str]:
    """The human-readable answer, preserving the stored sentence and Belege."""
    lines = [f"Derivation of {graph['roots'][0]} · premise depth {graph['depth']}"]
    for node in graph["nodes"]:
        lines.append("")
        lines += presenter.render_node(node, full, depth=graph["depth"])
    lines += presenter.render_warnings(graph)
    return lines


def register(subparsers) -> None:
    """Add the exact-id derivation reader to the door's command line."""
    parser = subparsers.add_parser(
        "derivation",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("id", help="the exact id of the conclusion statement")
    parser.add_argument(
        "--depth",
        type=nonnegative_depth,
        default=3,
        help="premise levels to include; 1 means immediate premises (default: 3)",
    )
    parser.add_argument("--full", action="store_true", help="print recorded quotes untrimmed")
    parser.add_argument(
        "--json",
        action="store_true",
        help="the answer as JSON: roots, depth, nodes, edges, warnings "
        "(door/presenter.py documents the statement object)",
    )
    parser.set_defaults(handler=run)


def run(args) -> int:
    store = store_module.load_store(args.store)
    store.require_unique_ids()
    graph = build_graph(store, args.id, args.depth)
    if args.json:
        print(presenter.dumps(graph, args.full))
        return 0
    for line in render(graph, args.full):
        print(line)
    return 0
