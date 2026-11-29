"""presenter — the one statement object every read verb answers with.

Which act this realizes: none.  Reading the store is not an act (L4).  Which
seam: L6's "Aussagewerk to Owner and to threads, answers | the door's read
verbs".  `ask`, `statement show` and `derivation` all answer with the object
built here; a verb decides only which statements it starts from (selection),
which explicit links it follows (direction) and how far (depth).  Nothing here
writes, migrates, validates or creates a segmentation, nothing asks the
Belegwerk again, and nothing adds a statement that is merely similar: a
neighbour is a statement an explicit, stored link names.

The answer (JSON, `--json` of all three verbs)::

    {
      "roots":    ids the verb started from, in its order,
      "depth":    how many link steps are expanded into full objects,
      "nodes":    statement objects, every id once: roots first, then by
                  distance (breadth first),
      "edges":    {from, to, link_type, position, cycle, dangling} for every
                  followed link; `from` is the statement that carries the link,
      "warnings": dangling pointers; non-discussable statements reached
                  through a link; for `statement show`, every id asked for
                  that no statement has
    }

`statement show` takes one id or several.  Several ids stand in `roots` in
the order given, each once.  An id no statement has refuses nothing: it
stands in `roots` and in `nodes` as the object a dangling link gets
(`available` false, every field of a statement null or empty), and one
warning, "<id>: no statement with this id in this store", comes first among
the warnings.  One known id gives exactly the answer it always gave.

`ask` adds "query", "count" (the full hits), "near_hits" ({id, missing}: all
words but one, rarest match first and capped by --near, part of "nodes" but
never of "roots"), "near_hits_total" (how many near hits there were before the
cap), "match" (per node id,
per query word, "stem" or "substring") and, with --quotes,
"matched_only_in_quote".  `ask` matches a word at a word start over a light
stem (door/stem.py), and falls back to the old substring test only for a word
of six characters or more that finds no word start; the head of a closed
compound («Angst» in «Existenzangst») counts as "substring" too.

A statement object (a node)::

    id, available (false: a link names an id no statement has),
    text, status, discussable, statement_author, kind, home,
    derivation, note,
    metadata          every other field of the record, as stored,
    terms             {"indexed":     [{term_id, label, label_alt, resolved}],
                       "occurrences": [{occurrence_id, surface, spans,
                                        substatement_ids, term_id, label,
                                        label_alt, resolved, segmentation_id,
                                        approval_state}]},
    segmentation      null, or the best stored segmentation:
                      {id, statement_id, schema_version, approval_state,
                       stale, coverage, substatements, term_occurrences,
                       relations, scalar_readings, statement_text_hash,
                       created_by, created_at, updated_by, updated_at, origin,
                       other_segmentation_ids},
    belege            [{statement_id, position, shape, locator, …the stored
                        Beleg fields…, verified, trimmed}],
    negative_findings [the linked findings, as stored],
    links             [{link_type, direction, phrase, id, text, status,
                        position, available}],
    chain             {others, reach, upstream, downstream, lateral}, see
                      below,
    distance, expanded, cycle

A link is a compact preview and nothing more: a linked statement brings no
segmentation, no Belege, no notes and no links of its own.  Only a depth
above 0 makes it a node, and then it is a node like every other.  Link types
are the stored ones and only those: every `statement_links` type as stored
(derived_from, supports, qualifies, contradicts), and the two older record
fields that name other statements, `merge_candidate` (its target_id) and
`components`.  `outgoing` means this statement carries the link; `incoming`
means another statement carries a link naming this one — for derived_from,
the statements derived from it.  `phrase` is how the link reads from this
statement's side, in Owner's words (PHRASES below): every link is shown from
both of its sides, `abgeleitet aus` on the conclusion and `daraus
abgeleitet` on the premise, `gestützt durch` on the statement borne out and
`stützt` on the one bearing it out, `widerspricht` and `widersprochen durch`,
`qualifiziert` and `qualifiziert durch`.  The stored row stands on its
carrier alone; the other side is computed here and stored nowhere.
`position` is the link's place among the carrier's links of that type,
counted from 1.

The chain: every statement connected to this one through stored links,
however many steps away and whatever the type, so that a statement in the
middle of a chain 1 … 10 says that 2 and 1 stand behind it and 4 … 10 ahead
of it.  `others` is how many such statements there are, `reach` the largest
number of link steps to one of them (so `--depth <reach>` expands the whole
chain), and the members stand in three lists of {id, status, available},
nearest first: `upstream`, what this statement rests on, transitively — its
premises and theirs, the statements bearing it out and those bearing them
out, the components of a compound; `downstream`, what rests on it the same
way; `lateral`, the rest of the chain, connected only through a qualifies,
contradicts or merge link or through a shared member (a co-premise, another
conclusion of the same premise).  A statement on a cycle can stand in both
`upstream` and `downstream`.  Computed at read time from the stored links,
never stored (L6: answers are computed at read time), never a mechanism:
nothing propagates along a chain and nothing is defeated by one.

The terms: `indexed` resolves the statement's index terms (the ids the
search reads the labels of) to their labels.  `occurrences` are the term
occurrences of the shown segmentation; a term is resolved only through a
stored term_id, never by matching a surface against a label, and each
occurrence carries its segmentation's approval state, so a draft never reads
as a checked analysis (L3, statement 9).

The best segmentation: current wording before stale, then attested before
proposed before draft, then the higher schema version, then the latest
change.  The others are named in other_segmentation_ids.

The Belege: `position` is the row's half of the belege table's key, `locator`
the name the beleg verb uses (null for an extraction-era Beleg, which keeps
its evidence_id or evidence_anchor and source), `verified` the verification
block stored at entry or null — a stored block, never a fresh check.  A quote
or table value longer than the screen limit is trimmed, and `trimmed` says so,
unless --full is given; this holds for text and for JSON alike.
"""

from __future__ import annotations

import argparse
import copy
import json

from . import persons, profile
from . import segmentations as segmentation_module
from . import store as store_module
from .beleg import locator_of
from .ingest import SUPPORTS, shape_of
from .store import DERIVED_FROM, Statement, Store, StoreError, id_sort_key

QUOTE_LIMIT = 200

OUTGOING = "outgoing"
INCOMING = "incoming"

# The two record fields older than the links table that name other
# statements.  They are link types under their own stored names.
MERGE_CANDIDATE = "merge_candidate"
COMPONENTS = "components"
QUALIFIES = "qualifies"
CONTRADICTS = "contradicts"

# How each stored link reads from its two sides, in Owner's words.  The row
# stands on its carrier and names a target, and no act writes a record outside
# itself (L4 Never), so the target's side is computed at read time from the
# same row.  `supports` is oriented as Ingest writes it (door/ingest.py,
# check_supports: "another statement of the store bears this one out"): the
# carrier is the statement borne out, the target the one bearing it out.
# `derived_from` and `components` point the same way, from what rests to what
# it rests on.  `qualifies` and `contradicts` read as the field name says:
# the carrier qualifies or contradicts the target.  The order of this table
# is the order the text output shows the groups in.
PHRASES = {
    (DERIVED_FROM, OUTGOING): "abgeleitet aus",
    (SUPPORTS, OUTGOING): "gestützt durch",
    (DERIVED_FROM, INCOMING): "daraus abgeleitet",
    (SUPPORTS, INCOMING): "stützt",
    (CONTRADICTS, OUTGOING): "widerspricht",
    (CONTRADICTS, INCOMING): "widersprochen durch",
    (QUALIFIES, OUTGOING): "qualifiziert",
    (QUALIFIES, INCOMING): "qualifiziert durch",
    (COMPONENTS, OUTGOING): "Bestandteile",
    (COMPONENTS, INCOMING): "Bestandteil von",
    (MERGE_CANDIDATE, OUTGOING): "Zusammenführung vorgeschlagen mit",
    (MERGE_CANDIDATE, INCOMING): "Zusammenführung vorgeschlagen von",
}

# The link types along which one statement rests on another, carrier on
# target.  They give a chain its two ends, what a statement rests on and what
# rests on it; the other types connect without an above or below.
RESTS_ON = (DERIVED_FROM, SUPPORTS, COMPONENTS)

# What the chain's three lists are called when Owner reads them.
CHAIN_WORDS = (
    ("upstream", "worauf sie ruht"),
    ("downstream", "was auf ihr ruht"),
    ("lateral", "sonst verbunden"),
)

# Record fields the object shows under their own names; everything else in
# the record goes under "metadata", so the object drops nothing it holds.
NAMED_FIELDS = (
    "id",
    "text",
    "status",
    "kind",
    "statement_author",
    "derivation",
    "note",
    "belege",
    "terms",
    "statement_links",
)

APPROVAL_RANK = {"attested": 0, "proposed": 1, "draft": 2}
SEGMENTATION_AREAS = ("substatements", "term_occurrences", "relations", "scalar_readings")
SEGMENTATION_STAMPS = (
    "statement_text_hash",
    "created_by",
    "created_at",
    "updated_by",
    "updated_at",
    "origin",
)

EXTRACTION_MARKS = ("evidence_id", "evidence_anchor", "source")


def nonnegative_depth(value: str) -> int:
    """An argparse value for a finite, non-negative expansion depth."""
    try:
        depth = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("depth must be a whole number") from error
    if depth < 0:
        raise argparse.ArgumentTypeError("depth must be 0 or greater")
    return depth


def follow_all(link: dict) -> bool:
    """Every explicit link, in both directions."""
    return True


def phrase_of(link_type: str, direction: str) -> str:
    """How a link reads from one side; a type the table does not know keeps its name."""
    known = PHRASES.get((link_type, direction))
    if known is not None:
        return known
    return f"{link_type} →" if direction == OUTGOING else f"← {link_type}"


def phrase_rank(link: dict) -> int:
    """The place of a link's group in the text output; unknown types come last."""
    keys = list(PHRASES)
    key = (link["link_type"], link["direction"])
    return keys.index(key) if key in keys else len(keys)


def follow_premises(link: dict) -> bool:
    """Only the statements a statement was derived from."""
    return link["link_type"] == DERIVED_FROM and link["direction"] == OUTGOING


# --- the parts of one object ------------------------------------------------


def outgoing_links(statement: Statement) -> list[tuple[str, str, int]]:
    """(link type, target id, position) for every link this statement carries.

    The statement's own order is kept; a repeated (type, target) pair is shown
    once, at its first position.
    """
    found: list[tuple[str, str, int]] = []
    seen: set[tuple[str, str]] = set()
    counts: dict[str, int] = {}

    def add(link_type, target) -> None:
        if not isinstance(link_type, str) or not link_type:
            return
        if not isinstance(target, str) or not target:
            return
        counts[link_type] = counts.get(link_type, 0) + 1
        if (link_type, target) in seen:
            return
        seen.add((link_type, target))
        found.append((link_type, target, counts[link_type]))

    for link in statement.statement_links:
        add(link.get("type"), link.get("target"))
    merge = statement.record.get(MERGE_CANDIDATE)
    if isinstance(merge, dict):
        add(MERGE_CANDIDATE, merge.get("target_id"))
    components = statement.record.get(COMPONENTS)
    if isinstance(components, list):
        for component in components:
            add(COMPONENTS, component)
    return found


def indexed_terms(statement: Statement, terms: dict) -> list[dict]:
    """The statement's index terms with their labels; an unknown id stays unresolved."""
    out = []
    for term_id in statement.terms:
        term = terms.get(term_id)
        out.append(
            {
                "term_id": term_id,
                "label": term.get("label") if term else None,
                "label_alt": term.get("label_alt") if term else None,
                "resolved": term is not None,
            }
        )
    return out


def rank_segmentations(rows: list[dict], text: str) -> list[dict]:
    """Best first: current wording, approval, schema version, latest change."""
    ordered = sorted(
        rows,
        key=lambda row: (row.get("updated_at") or "", id_sort_key(row.get("id") or "")),
        reverse=True,
    )
    ordered.sort(
        key=lambda row: (
            segmentation_module.stale(row, text),
            APPROVAL_RANK.get(row.get("approval_state"), len(APPROVAL_RANK)),
            -(row.get("schema_version") or 0),
        )
    )
    return ordered


def segmentation_view(row: dict, text: str, others: list[str] = ()) -> dict:
    """One stored segmentation with its payload areas at the top level."""
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    view = {
        "id": row.get("id"),
        "statement_id": row.get("statement_id"),
        "schema_version": row.get("schema_version"),
        "approval_state": row.get("approval_state"),
        "stale": segmentation_module.stale(row, text),
        "coverage": payload.get("coverage"),
    }
    for area in SEGMENTATION_AREAS:
        value = payload.get(area)
        view[area] = value if isinstance(value, list) else []
    other_keys = {
        key: value
        for key, value in payload.items()
        if key != "coverage" and key not in SEGMENTATION_AREAS
    }
    if other_keys:
        view["payload_other"] = other_keys
    for key in SEGMENTATION_STAMPS:
        view[key] = row.get(key)
    view["other_segmentation_ids"] = list(others)
    return view


def beleg_shape(beleg: dict) -> str | None:
    shape = shape_of(beleg)
    if shape is None and any(beleg.get(key) for key in EXTRACTION_MARKS):
        return "extraction_era"
    return shape


def beleg_view(statement_id: str, position: int, beleg: dict) -> dict:
    """One Beleg as stored, with its key, its locator and its stored verification."""
    view = {
        "statement_id": statement_id,
        "position": position,
        "shape": beleg_shape(beleg),
        "locator": locator_of(beleg),
    }
    for key, value in beleg.items():
        view.setdefault(key, value)
    view.setdefault("verified", None)
    view["trimmed"] = False
    return view


def dangling_node(statement_id: str, links: list[dict], chain: dict | None = None) -> dict:
    """The object for an id a link names and no statement has."""
    return {
        "id": statement_id,
        "available": False,
        "text": None,
        "status": None,
        "discussable": None,
        "statement_author": None,
        "kind": None,
        "home": None,
        "derivation": None,
        "note": None,
        "metadata": {},
        "terms": {"indexed": [], "occurrences": []},
        "segmentation": None,
        "belege": [],
        "negative_findings": [],
        "links": links,
        "chain": chain if chain is not None else empty_chain(),
    }


def empty_chain() -> dict:
    return {"others": 0, "reach": 0, "upstream": [], "downstream": [], "lateral": []}


# --- the reader -------------------------------------------------------------


class Reader:
    """Builds statement objects and answers over one loaded store.

    The segmentations are read once, on first use, and only from a database
    store; a file store has none.  The database loader usually brings them in
    its one call; only when it did not are they asked for here.  The reverse
    of every link is computed here at read time and stored nowhere (L6:
    answers are computed at read time).
    """

    def __init__(self, store: Store, segmentation_rows: list[dict] | None = None):
        self.store = store
        self._segmentation_rows = segmentation_rows
        self._segmentations: dict | None = None
        self._incoming: dict | None = None
        self._graph: dict | None = None

    # the store's facts, indexed once

    def segmentations_of(self, statement_id: str) -> list[dict]:
        if self._segmentations is None:
            rows = self._segmentation_rows
            if rows is None:
                rows = self.store.segmentation_rows
            if rows is None:
                rows = (
                    segmentation_module.rows(self.store.root)
                    if self.store.backend == "dolt"
                    else []
                )
            index: dict = {}
            for row in rows:
                index.setdefault(row.get("statement_id"), []).append(row)
            self._segmentations = index
        return self._segmentations.get(statement_id, [])

    def incoming(self, statement_id: str) -> list[tuple[str, str, int]]:
        """(link type, carrier id, position) for every link naming this id."""
        if self._incoming is None:
            index: dict = {}
            for statement in self.store.statements:
                for link_type, target, position in outgoing_links(statement):
                    index.setdefault(target, []).append((link_type, statement.id, position))
            for found in index.values():
                found.sort(key=lambda item: (item[0], id_sort_key(item[1])))
            self._incoming = index
        return self._incoming.get(statement_id, [])

    def graph(self) -> dict:
        """Every stored link once, indexed three ways for walking a chain.

        `around` joins the two ends of every link whatever its type; `up`
        leads from a statement to what it rests on, `down` the other way, both
        only along RESTS_ON.  Ids a link names and no statement has are in the
        graph like any other: the chain shows them, marked.
        """
        if self._graph is None:
            around: dict[str, set] = {}
            up: dict[str, set] = {}
            down: dict[str, set] = {}
            for statement in self.store.statements:
                for link_type, target, _ in outgoing_links(statement):
                    around.setdefault(statement.id, set()).add(target)
                    around.setdefault(target, set()).add(statement.id)
                    if link_type in RESTS_ON:
                        up.setdefault(statement.id, set()).add(target)
                        down.setdefault(target, set()).add(statement.id)
            self._graph = {"around": around, "up": up, "down": down}
        return self._graph

    def chain(self, statement_id: str) -> dict:
        """Every statement connected to this one through links, however far.

        Three breadth-first walks from the statement: over every link for the
        whole chain and its reach, along RESTS_ON downwards for what it rests
        on and upwards for what rests on it.  Nearest first, ids in store
        order within one distance.  The rest of the chain is lateral.
        """
        graph = self.graph()

        def walk(adjacency: dict) -> tuple[list[str], int]:
            distance = {statement_id: 0}
            queue = [statement_id]
            for current in queue:
                for other in sorted(adjacency.get(current, ()), key=id_sort_key):
                    if other not in distance:
                        distance[other] = distance[current] + 1
                        queue.append(other)
            return queue[1:], max(distance.values())

        everything, reach = walk(graph["around"])
        upstream, _ = walk(graph["up"])
        downstream, _ = walk(graph["down"])
        placed = set(upstream) | set(downstream)
        lateral = [other for other in everything if other not in placed]

        def members(ids: list[str]) -> list[dict]:
            out = []
            for other in ids:
                statement = self.store.by_id.get(other)
                out.append(
                    {
                        "id": other,
                        "status": statement.record.get("status") if statement else None,
                        "available": statement is not None,
                    }
                )
            return out

        return {
            "others": len(everything),
            "reach": reach,
            "upstream": members(upstream),
            "downstream": members(downstream),
            "lateral": members(lateral),
        }

    # one object

    def preview(self, link_type: str, direction: str, other_id: str, position: int) -> dict:
        other = self.store.by_id.get(other_id)
        return {
            "link_type": link_type,
            "direction": direction,
            "phrase": phrase_of(link_type, direction),
            "id": other_id,
            "text": other.record.get("text") if other else None,
            "status": other.record.get("status") if other else None,
            "position": position,
            "available": other is not None,
        }

    def incoming_previews(self, statement_id: str) -> list[dict]:
        out = []
        seen = set()
        for link_type, carrier, position in self.incoming(statement_id):
            if (link_type, carrier) in seen:
                continue
            seen.add((link_type, carrier))
            out.append(self.preview(link_type, INCOMING, carrier, position))
        return out

    def links(self, statement: Statement) -> list[dict]:
        out = [
            self.preview(link_type, OUTGOING, target, position)
            for link_type, target, position in outgoing_links(statement)
        ]
        return out + self.incoming_previews(statement.id)

    def segmentation(self, statement: Statement) -> tuple[dict | None, list[dict]]:
        """The best segmentation's view and its resolved term occurrences."""
        rows = self.segmentations_of(statement.id)
        if not rows:
            return None, []
        ranked = rank_segmentations(rows, statement.text)
        best = ranked[0]
        view = segmentation_view(best, statement.text, [row.get("id") for row in ranked[1:]])
        return view, segmentation_module.resolved_terms(best, self.store.terms)

    def belege(self, statement: Statement) -> list[dict]:
        raw = statement.record.get("belege") or []
        positions = self.store.beleg_positions.get(statement.id)
        if not positions or len(positions) != len(raw):
            positions = list(range(len(raw)))
        return [
            beleg_view(statement.id, position, beleg)
            for position, beleg in zip(positions, raw)
            if isinstance(beleg, dict)
        ]

    def node(self, statement_id: str) -> dict:
        """The full statement object for one id."""
        statement = self.store.by_id.get(statement_id)
        if statement is None:
            return dangling_node(
                statement_id, self.incoming_previews(statement_id), self.chain(statement_id)
            )
        record = statement.record
        segmentation, occurrences = self.segmentation(statement)
        findings = [
            {key: value for key, value in finding.items() if not key.startswith("_")}
            for finding in self.store.negatives_by_statement.get(statement.id, [])
        ]
        return {
            "id": statement.id,
            "available": True,
            "text": statement.text,
            "status": record.get("status"),
            "discussable": statement.discussable,
            "statement_author": record.get("statement_author"),
            **author_name(record.get("statement_author")),
            "kind": record.get("kind"),
            "home": statement.home,
            "derivation": statement.derivation or None,
            "note": record.get("note"),
            "metadata": {
                key: value for key, value in record.items() if key not in NAMED_FIELDS
            },
            "terms": {
                "indexed": indexed_terms(statement, self.store.terms),
                "occurrences": occurrences,
            },
            "segmentation": segmentation,
            "belege": self.belege(statement),
            "negative_findings": findings,
            "links": self.links(statement),
            "chain": self.chain(statement_id),
        }

    # the answer

    def answer(self, roots: list[str], depth: int = 0, follow=follow_all) -> dict:
        """The finite, de-duplicated answer starting from `roots`.

        Breadth first, so every node gets its shortest distance and is built
        and expanded once, however many paths reach it; a cycle becomes an
        edge, never a second visit.  Links of a node at the depth boundary
        stay previews.
        """
        nodes: dict[str, dict] = {}
        edges: dict[tuple, dict] = {}
        warnings: list[str] = []
        distances: dict[str, int] = {}
        queue: list[str] = []
        for root in roots:
            if root not in distances:
                distances[root] = 0
                queue.append(root)

        def warn(text: str) -> None:
            if text not in warnings:
                warnings.append(text)

        for statement_id in queue:
            distance = distances[statement_id]
            node = self.node(statement_id)
            node.update(distance=distance, expanded=False, cycle=False)
            nodes[statement_id] = node
            if not node["available"]:
                continue
            for link in node["links"]:
                if link["direction"] == OUTGOING and not link["available"]:
                    warn(
                        f"{link['id']}: dangling {link['link_type']} pointer on "
                        f"{statement_id}; no statement exists"
                    )
            if distance > 0 and not node["discussable"]:
                warn(
                    f"{statement_id}: status {node['status']!r}; kept outside the "
                    "discussable set"
                )
            if distance >= depth:
                continue
            node["expanded"] = True
            for link in node["links"]:
                if not follow(link):
                    continue
                other = link["id"]
                if link["direction"] == OUTGOING:
                    carrier, target = statement_id, other
                else:
                    carrier, target = other, statement_id
                key = (carrier, target, link["link_type"])
                if key not in edges:
                    edges[key] = {
                        "from": carrier,
                        "to": target,
                        "link_type": link["link_type"],
                        "position": link["position"],
                        "cycle": False,
                        "dangling": target not in self.store.by_id,
                    }
                if other not in distances:
                    distances[other] = distance + 1
                    queue.append(other)

        mark_cycles(nodes, list(edges.values()))
        return {
            "roots": list(dict.fromkeys(roots)),
            "depth": depth,
            "nodes": list(nodes.values()),
            "edges": list(edges.values()),
            "warnings": warnings,
        }


def statement_answer(
    store: Store, statement_id: str, depth: int = 0, follow=follow_all
) -> dict:
    """The answer for one exact id; `statement show` and `derivation` both use it.

    At depth 0 nothing is followed, so the two verbs return the same answer.
    """
    if statement_id not in store.by_id:
        raise StoreError(f"no statement {statement_id!r} in this store")
    return Reader(store).answer([statement_id], depth, follow)


def unknown_id_warning(statement_id: str) -> str:
    return f"{statement_id}: no statement with this id in this store"


def statements_answer(
    store: Store, statement_ids: list[str], depth: int = 0, follow=follow_all
) -> dict:
    """The answer for several exact ids, in the order given; `statement show` uses it.

    An id no statement has does not refuse the call.  It stays in `roots` and
    in `nodes` as the object a dangling link gets, available false, and its
    warning comes first.  For one known id this is statement_answer's answer.
    """
    answer = Reader(store).answer(statement_ids, depth, follow)
    unknown = [sid for sid in answer["roots"] if sid not in store.by_id]
    answer["warnings"] = [unknown_id_warning(sid) for sid in unknown] + answer["warnings"]
    return answer


def mark_cycles(nodes: dict, edges: list[dict]) -> None:
    """Mark exactly the edges, and their endpoints, that lie on a directed cycle."""
    adjacency: dict[str, list[str]] = {}
    for edge in edges:
        if not edge["dangling"]:
            adjacency.setdefault(edge["from"], []).append(edge["to"])

    def reaches(start: str, target: str) -> bool:
        todo = [start]
        seen: set[str] = set()
        while todo:
            current = todo.pop()
            if current == target:
                return True
            if current in seen:
                continue
            seen.add(current)
            todo.extend(adjacency.get(current, []))
        return False

    for edge in edges:
        if not edge["dangling"] and reaches(edge["to"], edge["from"]):
            edge["cycle"] = True
            nodes[edge["from"]]["cycle"] = True
            nodes[edge["to"]]["cycle"] = True


# --- output -----------------------------------------------------------------


def trim(text: str, limit: int = QUOTE_LIMIT) -> str:
    """Shorten for the screen and say so; the record keeps its wording."""
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + " …"


def for_output(answer: dict, full: bool) -> dict:
    """A copy of the answer with long quotes and cell values trimmed, unless full."""
    out = copy.deepcopy(answer)
    if full:
        return out
    for node in out["nodes"]:
        for beleg in node["belege"]:
            for key in ("quote", "value"):
                value = beleg.get(key)
                if isinstance(value, str) and len(value) > QUOTE_LIMIT:
                    beleg[key] = trim(value)
                    beleg["trimmed"] = True
    return out


def dumps(answer: dict, full: bool) -> str:
    return json.dumps(for_output(answer, full), ensure_ascii=False, indent=1)


def indent(text: str, prefix: str) -> list[str]:
    """Keep a multi-line text's own line breaks; indent every line."""
    return [prefix + line for line in (text or "").splitlines()] or [prefix]


def pages(beleg: dict) -> str:
    """Printed pages — the printed folio, null where none is recoverable (L2)."""
    printed = [str(p) for p in (beleg.get("printed_pages") or []) if str(p).strip()]
    return ", ".join(printed) if printed else "none recorded"


def is_table_beleg(beleg: dict) -> bool:
    """A Beleg that points at a cell rather than at a span of running text."""
    return beleg.get("table") is not None and beleg.get("value") is not None


def render_recorded_verification(beleg: dict) -> str:
    """Only the verification stored on a Beleg; never a claim of a fresh cite()."""
    verified = beleg.get("verified")
    if isinstance(verified, dict):
        return "         recorded verification: " + json.dumps(
            verified, ensure_ascii=False, sort_keys=True
        )
    return "         recorded verification: none"


def position_mark(beleg: dict) -> str:
    position = beleg.get("position")
    return "" if position is None else f" · position {position}"


def render_table_beleg(beleg: dict, full: bool) -> list[str]:
    """One table Beleg: the selector, the value, the work, the printed pages.

    A table value is referenced by table selector, never by flattened row text
    (L2), so what is shown is the selector that fetches it again — the table's
    index, the row and the column — and the value that stood in the cell.
    """
    work = beleg.get("work") or "work not recorded"
    value = beleg.get("value") or ""
    shown = value if full else trim(value)
    lines = [
        f"  Beleg: Table {beleg['table']}, row {beleg.get('row')}, "
        f"column {beleg.get('column')}: {shown} · {work} · printed pages {pages(beleg)}"
        + position_mark(beleg)
    ]
    if beleg.get("doc_id"):
        lines.append(f"         doc {beleg['doc_id']}")
    if beleg.get("note"):
        lines.append(f"         note on the Beleg: {beleg['note']}")
    return lines


def render_beleg(beleg: dict, full: bool) -> list[str]:
    """One Beleg: work, printed pages, then the quote or the source path.

    Three shapes live in the store.  A Belegwerk-side passage carries doc_id,
    offsets and the quote and shows the quote.  A table Beleg carries the
    table's selector and the cell's value and shows those.  An extraction-era
    Beleg carries a repo-relative source file and an anchor instead (L6 debt,
    to be re-anchored through cite), and it can only show where it points — a
    quote it does not hold is never invented here.
    """
    if is_table_beleg(beleg):
        return render_table_beleg(beleg, full)
    work = beleg.get("work") or "work not recorded"
    lines = [f"  Beleg: {work} · printed pages {pages(beleg)}" + position_mark(beleg)]
    quote = beleg.get("quote")
    if isinstance(quote, str) and quote.strip():
        shown = quote if full else trim(quote)
        lines += indent(shown, "         ")
        if beleg.get("doc_id"):
            span = ""
            if beleg.get("text_start") is not None and beleg.get("text_end") is not None:
                span = f" {beleg['text_start']}–{beleg['text_end']}"
            lines.append(f"         doc {beleg['doc_id']}{span}")
    else:
        anchor = beleg.get("evidence_id") or beleg.get("evidence_anchor")
        source = beleg.get("source") or "source not recorded"
        lines.append(f"         source: {source}" + (f" ({anchor})" if anchor else ""))
        lines.append("         no quote on this Beleg (extraction era, awaits re-anchoring)")
    if beleg.get("note"):
        lines.append(f"         note on the Beleg: {beleg['note']}")
    return lines


def render_negative(finding: dict) -> str:
    """One negative finding in one line: not found in what was examined (L4)."""
    what = finding.get("claim_negated") or finding.get("befund") or finding.get("text") or ""
    scope = finding.get("scope") or ""
    query = finding.get("query") or ""
    bits = [trim(str(what), 160)]
    if query:
        bits.append(f"query {query!r}")
    if scope:
        bits.append(f"in {trim(str(scope), 80)}")
    return " · ".join(b for b in bits if b)


# statement_author, in Owner's words (schema.json, the owner); the owner's
# token and name are the profile's person.owner_token and person.name, and in
# a store with a list of persons every person's (door/persons.py).
def author_words() -> dict:
    known = persons.names() or {store_module.owner_token(): store_module.owner_name()}
    words = {"llm": "llm — vom Modell vorgeschlagen"}
    for token, name in known.items():
        words[token] = f"{token} — {name} formuliert"
        words[f"{token}+llm"] = (
            f"{token}+llm — {profile.genitive(name)} Entwurf, vom Modell vervollständigt"
        )
    return words


def author_name(author) -> dict:
    """{"author_name": NAME} for the statement object, only in a store with a list."""
    known = persons.names()
    if known is None or not isinstance(author, str):
        return {}
    return {"author_name": known.get(author.removesuffix("+llm"))}

APPROVAL_WORDS = {
    "draft": "draft — Entwurf, nicht geprüft",
    "proposed": "proposed — zur Prüfung vorgeschlagen",
    "attested": "attested — geprüft",
}


def preview_line(link: dict, numbered: bool) -> str:
    number = f"{link['position']}. " if numbered and link["position"] is not None else ""
    if not link["available"]:
        return f"    {number}{link['id']} · no statement with this id"
    return f"    {number}{link['id']} · {link['status'] or ''} · {link['text']}"


def link_groups(links: list[dict], skip=()) -> list[tuple[str, list[dict]]]:
    """The links by (type, direction), each group under its phrase, in PHRASES order."""
    groups: dict[tuple, list[dict]] = {}
    for link in links:
        key = (link["link_type"], link["direction"])
        if key in skip:
            continue
        groups.setdefault(key, []).append(link)
    ordered = sorted(groups.items(), key=lambda item: phrase_rank(item[1][0]))
    return [(phrase_of(*key), group) for key, group in ordered]


def render_link_group(phrase: str, group: list[dict], numbered: bool = False) -> list[str]:
    """One side of one link type: the phrase with the ids, then a preview each."""
    lines = [f"  {phrase}: " + ", ".join(link["id"] for link in group)]
    lines += [preview_line(link, numbered=numbered) for link in group]
    return lines


def chain_member(member: dict) -> str:
    """An id, marked where the statement is missing or out of the discussable set."""
    if not member["available"]:
        return f"{member['id']} (kein Datensatz)"
    if member["status"] in ("parked", "rejected"):
        return f"{member['id']} ({member['status']})"
    return member["id"]


def render_chain(node: dict) -> list[str]:
    """The whole chain a statement stands in, as ids: what lies behind it and ahead."""
    chain = node.get("chain") or empty_chain()
    if not chain["others"]:
        return []
    count = (
        "1 weitere Aussage hängt"
        if chain["others"] == 1
        else f"{chain['others']} weitere Aussagen hängen"
    )
    steps = "1 Schritt" if chain["reach"] == 1 else f"{chain['reach']} Schritte"
    lines = [
        f"  Kette: {count} über Verbindungen mit {node['id']} zusammen · "
        f"bis {steps} entfernt"
    ]
    for key, words in CHAIN_WORDS:
        if chain[key]:
            lines.append(f"    {words}: " + ", ".join(chain_member(m) for m in chain[key]))
    return lines


def quoted_spans(spans: list) -> str:
    return " … ".join(
        f"«{span.get('text')}»" for span in spans if isinstance(span, dict)
    )


def render_scalar(reading: dict) -> str:
    kind = reading.get("kind")
    if kind == "directional_association":
        predictor = reading.get("predictor") or {}
        outcome = reading.get("outcome") or {}
        return (
            f"{reading.get('id')} directional_association on {reading.get('relation_ref')}: "
            f"{predictor.get('ref')} {predictor.get('direction')} → "
            f"{outcome.get('ref')} {outcome.get('direction')} · "
            f"{reading.get('functional_form')}"
        )
    if kind == "temporal_change":
        variable = reading.get("variable") or {}
        return (
            f"{reading.get('id')} temporal_change: {variable.get('ref')} "
            f"{variable.get('direction')} · scope {reading.get('scope_ref')}"
        )
    return json.dumps(reading, ensure_ascii=False, sort_keys=True)


def render_segmentation(segmentation: dict | None, occurrences: list[dict]) -> list[str]:
    if segmentation is None:
        return ["  segmentation: none"]
    state = segmentation["approval_state"]
    wording = (
        "STALE — spans refer to an earlier wording"
        if segmentation["stale"]
        else "current wording"
    )
    lines = [
        f"  segmentation: {segmentation['id']} · {APPROVAL_WORDS.get(state, state)} · "
        f"segmentation/v{segmentation['schema_version']} · {wording}"
    ]
    coverage = segmentation.get("coverage")
    if isinstance(coverage, dict):
        lines.append(
            "    coverage: "
            + " · ".join(f"{area} {coverage.get(area)}" for area in SEGMENTATION_AREAS)
        )
    for item in segmentation["substatements"]:
        if not isinstance(item, dict):
            continue
        lines.append(
            f"    {item.get('id')} ({item.get('text_kind')}) "
            f"[{segmentation_module.spans_text(item.get('spans') or [])}]: {item.get('text')}"
        )
        if item.get("logic"):
            lines.append(
                "      logic: " + json.dumps(item["logic"], ensure_ascii=False, sort_keys=True)
            )
    lines += segmentation_module.render_resolved_terms(occurrences, "    ")
    for item in segmentation["relations"]:
        if not isinstance(item, dict):
            continue
        arguments = ", ".join(
            f"{argument.get('role')} {argument.get('ref')}"
            for argument in item.get("arguments") or []
            if isinstance(argument, dict)
        )
        lines.append(
            f"    {item.get('id')} {item.get('relation_type')} "
            f"{quoted_spans(item.get('predicate_spans') or [])}: {arguments} · "
            f"in {', '.join(item.get('substatement_ids') or [])}"
        )
    for item in segmentation["scalar_readings"]:
        if isinstance(item, dict):
            lines.append("    " + render_scalar(item))
    if segmentation.get("payload_other"):
        lines.append(
            "    other payload: "
            + json.dumps(segmentation["payload_other"], ensure_ascii=False, sort_keys=True)
        )
    if segmentation["other_segmentation_ids"]:
        lines.append(
            "    other segmentations of this statement: "
            + ", ".join(segmentation["other_segmentation_ids"])
        )
    return lines


def render_node(
    node: dict,
    full: bool,
    matched_in_quote: bool = False,
    depth: int = 0,
    note: str | None = None,
) -> list[str]:
    """One statement object, as Owner reads it.

    `matched_in_quote` says the words were found in a Beleg quote and not in
    the sentence: the source says it, the statement does not, and the line
    says so rather than letting the two look alike.  `note` is what `ask` has
    to say about this hit — a word it misses, or a word found only inside
    another word — and it stands on the head line for the same reason.
    """
    if not node["available"]:
        if node.get("distance") == 0:  # asked for by id, not named by a link
            lines = [f"{node['id']} · no statement with this id in this store"]
        else:
            lines = [f"{node['id']} · dangling pointer: no statement record has this id"]
        for link in node["links"]:
            lines.append(
                f"  named by {link['id']} ({link['link_type']} {link['position']})"
            )
        return lines
    mark = "discussable" if node["discussable"] else "kept, out of the discussable set"
    head = f"{node['id']} · {node['status'] or ''} · {mark}"
    if matched_in_quote:
        head += " · matched in Beleg quote"
    if note:
        head += f" · {note}"
    lines = [head]
    lines += indent(node["text"], "  ")
    if node["kind"]:
        lines.append(f"  kind: {node['kind']}")
    author = node["statement_author"]
    if author:
        lines.append(f"  author: {author_words().get(author, author)}")
    if node.get("cycle"):
        lines.append("  cycle: this statement lies on a cycle of the links shown")

    # A derived statement rests on statements, not on a passage (Owner,
    # 2026-09-10): what it was derived from stands where the Belege stand, in
    # the order the derivation named them, and how it follows stands under it.
    # So do the statements that bear this one out (supports, as Ingest writes
    # it): the Werkbank offers them as the statement's Beleg.
    premises = [link for link in node["links"] if follow_premises(link)]
    if premises:
        lines += render_link_group(phrase_of(DERIVED_FROM, OUTGOING), premises, numbered=True)
        if node["derivation"]:
            lines += indent("Ableitung: " + node["derivation"].strip(), "  ")
        else:
            # The door refuses a derived statement without its derivation
            # text, so only a record from before that rule can lack one.
            lines.append("  Ableitung: not recorded (older record)")
    borne_out_by = [
        link
        for link in node["links"]
        if link["link_type"] == SUPPORTS and link["direction"] == OUTGOING
    ]
    if borne_out_by:
        lines += render_link_group(phrase_of(SUPPORTS, OUTGOING), borne_out_by)
    belege = node["belege"]
    if belege:
        for beleg in belege:
            lines += render_beleg(beleg, full)
            lines.append(render_recorded_verification(beleg))
    elif premises or borne_out_by:
        lines.append("  no Beleg of its own: the evidence is the statements above")
    elif node["metadata"].get("no_support_found"):
        lines.append("  no Beleg attached yet (no_support_found)")
    else:
        lines.append("  no Beleg on this record")

    # Every other side of every link, each under its own words: the other end
    # of the same stored rows, computed at read time and stored nowhere — a
    # premise never learns that something was derived from it, a statement
    # never learns that another contradicts it, yet both are shown here.
    for phrase, group in link_groups(
        node["links"], skip=((DERIVED_FROM, OUTGOING), (SUPPORTS, OUTGOING))
    ):
        lines += render_link_group(phrase, group)
    # The whole chain, so that no statement is read as if it stood alone.
    lines += render_chain(node)

    indexed = node["terms"]["indexed"]
    if indexed:
        lines.append(
            "  terms: "
            + "; ".join(
                f"{item['term_id']} "
                + (
                    " / ".join(label for label in (item["label"], item["label_alt"]) if label)
                    if item["resolved"]
                    else "(no term record)"
                )
                for item in indexed
            )
        )
    lines += render_segmentation(node["segmentation"], node["terms"]["occurrences"])
    note = node["note"]
    if isinstance(note, str) and note.strip():
        lines.append("  note:")
        lines += indent(note.strip(), "    ")
    status_note = node["metadata"].get("status_note")
    if isinstance(status_note, str) and status_note.strip():
        lines.append("  status note:")
        lines += indent(status_note.strip(), "    ")
    # The reason the ruling gave : why this statement was
    # verworfen — superseded, a mere example, not wanted — where no repair is
    # named.  One line, beside the note it is not.
    grund = node["metadata"].get("grund")
    if isinstance(grund, str) and grund.strip():
        lines.append(f"  grund: {grund.strip()}")
    for finding in node["negative_findings"]:
        lines.append(f"  negative finding: {render_negative(finding)}")
    lines.append(f"  home: {node['home']}")
    if depth > 0 and not node.get("expanded") and node["links"]:
        lines.append(f"  linked statements beyond depth {depth} are shown as previews only")
    return lines


def render_warnings(answer: dict) -> list[str]:
    if not answer["warnings"]:
        return []
    return ["", "Warnings:"] + ["  " + warning for warning in answer["warnings"]]
