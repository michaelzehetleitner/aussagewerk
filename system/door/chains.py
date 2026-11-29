"""chains — the net of statements around a set of seeds, and a picture of it.

PROVISIONAL : a read verb built from the click dummy of the
same day, so that a net can be asked for and drawn without a script outside
the door.  It stands in no level page yet; where the pages and this module
disagree, the pages win, and this module changes.

Which act this realizes: none.  Reading the store is not an act (L4), and
nothing here is stored: no layout, no picture, no cache (L6).

Input: seed statements by id, and/or a question (`--ask WORD...`, repeatable;
each question is one group, and its hits, found as `ask` finds them by
words, are its seeds).  Output: the net around the seeds — every statement a
seed's chain names, every stored link among them with its words from both
sides, the islands (connected components) with the groups they contain, and
the verdict whether every group meets in one island.  `--json` gives it as
data; `--html` writes it as a page into tmp/ (door/chains_view.py) and prints
the path, or names it under `page` when `--json` is given too; without
either, a summary is printed.

A seed with no link at all is part of the answer (it is a seed) but no part
of any island; the page draws it only where a shared word attaches it.

Word sameness : beside the stored links, the answer names
every meaning-bearing word that two or more statements of the net carry —
a capitalised word of the sentence (a German noun, an abbreviation such as
DNA) or a word of one of its index terms, folded by the light stem `ask`
uses, so that Gartenhecke and Gartenhecken are one word.  It is computed,
not stored, and it is not a link: nothing in the store says these
statements are related, only that they speak of the same thing.  The
islands and the verdict are given twice, over the stored links alone and
with word sameness counted in.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import re

from . import ask as ask_module
from . import chains_view, presenter, profile
from . import stem as stem_module
from . import store as store_module
from .presenter import RESTS_ON

HELP = "the net of statements around seeds: chains, islands, a picture (provisional)"
DESCRIPTION = """\
The net around a set of seed statements (provisional read verb).

Seeds are ids, or the hits of a question (--ask WORD..., repeatable, each
one a group).  The net is every statement a seed's chain names, every stored
link among them, the islands they form, and whether the groups meet.
--json gives the net as data; --html writes a page into --out and prints its
path; otherwise a summary is printed.  Nothing is stored.
"""

SEED_GROUP = "Saat"

TOKEN = re.compile(r"[^\W\d_][^\W_]*", re.UNICODE)

# Capitalised only because they open a sentence, never a thing spoken of.
NOT_A_WORD = set("""
der die das den dem des ein eine einer eines einem einen bei je wer wenn wie was wo
es er sie wir ich man in im auf mit nach von vom zu zur zum um für aus unter über
ohne als auch nur nicht und oder aber desto diese dieser dieses diesen jede jeder
jedes alle beide sich so dass da dann durch gegen ob sowohl weder vor seit hier
dort daher dabei dagegen damit dazu beim sinkt steigt innerhalb außerhalb
the a an if when where who which it there this that these those both some most
all not no one two each every we they he she their his her our its to of for with
from by on at as is are was were be being been have has had do does did can may
might should would could will shall must among people between
""".split())
MIN_WORD = 4


def statement_words(store, statement, mid_sentence: set) -> dict[str, str]:
    """The meaning-bearing words of one statement: stem key -> surface form.

    A capitalised token counts unless it only opens the sentence and is
    never seen capitalised inside one; an all-caps token (DNA, UV) counts
    at two letters; the words of the statement's index terms count whatever
    their case, the labels being curated.
    """
    found: dict[str, str] = {}

    def take(token: str) -> None:
        found.setdefault(stem_module.stem(stem_module.fold(token)), token)

    tokens = TOKEN.findall(statement.text)
    for position, token in enumerate(tokens):
        if token.casefold() in NOT_A_WORD:
            continue
        if token.isupper() and 2 <= len(token) <= 6:
            take(token)
        elif len(token) >= MIN_WORD and token[0].isupper() and (position > 0 or token in mid_sentence):
            take(token)
    # An index term is a meaning-bearing unit as a whole (its label, in
    # either language), and its capitalised words count on their own.
    for term_id in statement.terms:
        term = store.terms.get(term_id) or {}
        for label in (term.get("label"), term.get("label_alt")):
            words = TOKEN.findall(label or "")
            if not words:
                continue
            key = " ".join(stem_module.stem(stem_module.fold(w)) for w in words)
            found.setdefault(key, label.strip())
            for token in words:
                if len(token) >= MIN_WORD and token[0].isupper() and token.casefold() not in NOT_A_WORD:
                    take(token)
    return found


def shared_words(store, ids: list[str]) -> list[dict]:
    """Every word two or more of the statements carry, with the ids carrying it."""
    mid_sentence: set = set()
    for statement in store.statements:
        for token in TOKEN.findall(statement.text)[1:]:
            if token[0].isupper():
                mid_sentence.add(token)
    carriers: dict[str, list[str]] = {}
    forms: dict[str, dict[str, int]] = {}
    for sid in ids:
        statement = store.by_id.get(sid)
        if statement is None:
            continue
        for key, form in statement_words(store, statement, mid_sentence).items():
            carriers.setdefault(key, []).append(sid)
            forms.setdefault(key, {})
            forms[key][form] = forms[key].get(form, 0) + 1
    out = []
    for key, sids in carriers.items():
        if len(sids) < 2:
            continue
        word = max(forms[key].items(), key=lambda item: (item[1], -len(item[0])))[0]
        out.append({"word": word, "key": key, "ids": sids})
    out.sort(key=lambda item: (-len(item["ids"]), item["word"].casefold()))
    return out


def seed_groups(store, args) -> tuple[list[dict], list[str]]:
    """The groups of seeds: the ids given, then one group per --ask question."""
    groups, warnings = [], []
    if args.seeds:
        seen = list(dict.fromkeys(args.seeds))
        for sid in seen:
            if sid not in store.by_id:
                warnings.append(presenter.unknown_id_warning(sid))
        groups.append({"name": SEED_GROUP, "kind": "ids", "words": [], "seeds": seen})
    for words in args.ask or []:
        hits = ask_module.search(
            store, words, show_all=args.all, all_words=args.all_words
        )["hits"]
        groups.append(
            {
                "name": " ".join(words),
                "kind": "ask",
                "words": list(words),
                "seeds": [hit.id for hit in hits],
            }
        )
    if not groups:
        raise argparse.ArgumentTypeError("give seed ids, or a question with --ask")
    return groups, warnings


def net(store, groups: list[dict], warnings: list[str]) -> dict:
    """The net: nodes, edges with words from both sides, islands, verdict."""
    reader = presenter.Reader(store)
    membership: dict[str, list[str]] = {}
    for group in groups:
        for sid in group["seeds"]:
            membership.setdefault(sid, [])
            if group["name"] not in membership[sid]:
                membership[sid].append(group["name"])
    wanted: set[str] = set(membership)
    for sid in list(membership):
        chain = reader.chain(sid)
        for key in ("upstream", "downstream", "lateral"):
            wanted.update(member["id"] for member in chain[key])
    ordered = sorted(wanted, key=store_module.id_sort_key)

    nodes, edges = [], []
    for sid in ordered:
        node = reader.node(sid)
        links = [
            {key: link[key] for key in ("link_type", "direction", "phrase", "id", "text", "status", "available")}
            for link in node["links"]
        ]
        nodes.append(
            {
                "id": sid,
                "available": node["available"],
                "text": node["text"],
                "status": node["status"],
                "kind": node["kind"],
                "groups": membership.get(sid, []),
                "seed": sid in membership,
                "linked": False,
                "chain_others": node["chain"]["others"],
                "chain_reach": node["chain"]["reach"],
                "links": links,
            }
        )
        for link in node["links"]:
            if link["direction"] == presenter.OUTGOING and link["id"] in wanted:
                edges.append(
                    {
                        "from": sid,
                        "to": link["id"],
                        "link_type": link["link_type"],
                        "phrase": link["phrase"],
                        "phrase_back": presenter.phrase_of(link["link_type"], presenter.INCOMING),
                        "rests_on": link["link_type"] in RESTS_ON,
                    }
                )
    linked = {edge["from"] for edge in edges} | {edge["to"] for edge in edges}
    for node in nodes:
        node["linked"] = node["id"] in linked

    names = [group["name"] for group in groups]
    seeds = set(membership)
    for group in groups:
        group["linked"] = sum(1 for sid in group["seeds"] if sid in linked)

    def islands_of(joins: list[tuple[str, str]], members: set) -> tuple[list[dict], set, dict]:
        """The islands over the given joins: components of two or more, the
        islands the seeds that take part lie in, and every id's island root."""
        parent = {sid: sid for sid in ordered}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b in joins:
            a, b = find(a), find(b)
            if a != b:
                parent[a] = b
        found: dict[str, list[str]] = {}
        for sid in ordered:
            found.setdefault(find(sid), []).append(sid)
        components = []
        for ids in sorted(found.values(), key=lambda ids: (-len(ids), store_module.id_sort_key(ids[0]))):
            if len(ids) < 2:
                continue
            counts: dict[str, int] = {}
            for sid in ids:
                for name in membership.get(sid, []):
                    counts[name] = counts.get(name, 0) + 1
            components.append(
                {"number": len(components) + 1, "size": len(ids), "groups": counts, "ids": ids}
            )
        return components, {find(sid) for sid in seeds if sid in members}, {sid: find(sid) for sid in ordered}

    # The islands over the stored links alone, whatever the link type.
    stored_joins = [(edge["from"], edge["to"]) for edge in edges]
    components, seed_islands, root_of = islands_of(stored_joins, linked)
    meeting = sum(1 for c in components if all(name in c["groups"] for name in names))

    # Where a statement comes from : the groups whose seeds
    # its island holds, over the stored links alone.  A seed's own group is
    # among them; a chain member inherits the groups of its island.
    island_groups: dict[str, set] = {}
    for sid in ordered:
        island_groups.setdefault(root_of[sid], set()).update(membership.get(sid, []))
    for node in nodes:
        node["reached_from"] = [n for n in names if n in island_groups[root_of[node["id"]]]]

    # Word sameness, counted in: every shared word joins its carriers.
    words = shared_words(store, ordered)
    worded = {sid for item in words for sid in item["ids"]}
    # A question's own word is shared by its hits by construction: named, but
    # marked, so the page need not draw a star of every hit around it.
    asked_keys = {
        stem_module.stem(stem_module.fold(word)) for group in groups for word in group["words"]
    }
    for item in words:
        item["seeds"] = sum(1 for sid in item["ids"] if sid in seeds)
        item["unlinked_seeds"] = sum(1 for sid in item["ids"] if sid in seeds and sid not in linked)
        item["question_word"] = item["key"] in asked_keys
    # And where a statement borders on another group only through a shared
    # word: the groups its word-mates are reached from, less its own.
    by_id = {node["id"]: node for node in nodes}
    bordering: dict[str, set] = {sid: set() for sid in ordered}
    for item in words:
        present: set = set()
        per_group: dict[str, int] = {}
        for sid in item["ids"]:
            reached = by_id[sid]["reached_from"]
            present.update(reached)
            for name in reached:
                per_group[name] = per_group.get(name, 0) + 1
        for sid in item["ids"]:
            bordering[sid].update(present - set(by_id[sid]["reached_from"]))
        # A bridge: a word that statements reached from different groups carry.
        item["groups"] = {name: per_group[name] for name in names if name in per_group}
        item["bridge"] = len(item["groups"]) >= 2
    for node in nodes:
        node["word_linked_to"] = [n for n in names if n in bordering[node["id"]]]
    word_joins = [(item["ids"][0], sid) for item in words for sid in item["ids"][1:]]
    components_with_words, seed_islands_with_words, _ = islands_of(
        stored_joins + word_joins, linked | worded
    )
    meeting_with_words = sum(
        1 for c in components_with_words if all(name in c["groups"] for name in names)
    )
    return {
        "groups": groups,
        "nodes": nodes,
        "edges": edges,
        "shared_words": words,
        "components": components,
        "components_with_words": components_with_words,
        "verdict": {
            "groups": len(groups),
            "components_with_every_group": meeting,
            "connected": meeting > 0 if len(groups) >= 2 else len(seed_islands) == 1,
            "seed_islands": len(seed_islands),
            "components_with_every_group_with_words": meeting_with_words,
            "connected_with_words": (
                meeting_with_words > 0
                if len(groups) >= 2
                else len(seed_islands_with_words) == 1
            ),
            "seed_islands_with_words": len(seed_islands_with_words),
        },
        "counts": {
            "seeds": len(seeds),
            "nodes": len(nodes),
            "linked": len(linked),
            "unlinked_seeds": sum(1 for sid in seeds if sid not in linked),
            "chain_only": sum(1 for sid in ordered if sid not in seeds),
            "edges": len(edges),
            "islands": len(components),
            "shared_words": len(words),
            "unlinked_seeds_with_a_shared_word": sum(
                1 for sid in seeds if sid not in linked and sid in worded
            ),
            "islands_with_words": len(components_with_words),
            "bordering_another_group_by_word": sum(1 for node in nodes if node["word_linked_to"]),
        },
        "warnings": list(warnings),
    }


def render(answer: dict) -> list[str]:
    """The summary, as Owner reads it: groups, counts, islands, the verdict."""
    lines = []
    for group in answer["groups"]:
        what = "ids" if group["kind"] == "ids" else "Frage " + " ".join(repr(w) for w in group["words"])
        lines.append(
            f"{group['name']} · {what} · {len(group['seeds'])} Saat-Aussagen · "
            f"{group['linked']} davon verkettet"
        )
    counts = answer["counts"]
    lines.append(
        f"Netz: {counts['nodes']} Aussagen ({counts['seeds']} Saat, {counts['chain_only']} nur über "
        f"die Kette) · {counts['edges']} Verbindungen · {counts['islands']} Inseln · "
        f"{counts['unlinked_seeds']} Saat-Aussagen ohne Verbindung"
    )
    for island in answer["components"]:
        groups = ", ".join(f"{name} {n}" for name, n in island["groups"].items()) or "keine Saat"
        lines.append(f"  Insel {island['number']} · {island['size']} Aussagen · {groups}")
        lines.append("    " + ", ".join(island["ids"]))
    verdict = answer["verdict"]
    lines += verdict_lines(answer, "", "", "seed_islands", "connected", "components_with_every_group")
    words = answer["shared_words"]
    if words:
        lines.append(
            f"Wortgleichheit: {len(words)} Wörter tragen je zwei oder mehr Aussagen des Netzes · "
            f"damit {counts['islands_with_words']} Inseln statt {counts['islands']} · "
            f"{counts['unlinked_seeds_with_a_shared_word']} der {counts['unlinked_seeds']} "
            "Saat-Aussagen ohne Verbindung hängen so an anderen"
        )
        for item in words[:25]:
            unlinked = f" · {item['unlinked_seeds']} davon sonst unverbunden" if item["unlinked_seeds"] else ""
            asked = " · Fragewort" if item["question_word"] else ""
            lines.append(f"  {item['word']} · {len(item['ids'])} Aussagen{unlinked}{asked}")
        if len(words) > 25:
            lines.append(f"  … und {len(words) - 25} weitere Wörter (--json nennt alle)")
        if len(answer["groups"]) >= 2:
            bridges = [item for item in words if item["bridge"]]
            lines.append(
                f"  Brücken, Wörter in Aussagen verschiedener Gruppen: {len(bridges)} · "
                f"Aussagen, die nur über ein Wort an eine andere Gruppe grenzen: "
                f"{counts['bordering_another_group_by_word']} (--json: word_linked_to)"
            )
            for item in bridges:
                sides = " · ".join(f"{name} {n}" for name, n in item["groups"].items())
                lines.append(f"    {item['word']} · {sides}")
        lines += verdict_lines(
            answer, "mit Wortgleichheit: ", "_with_words", "seed_islands", "connected",
            "components_with_every_group",
        )
    for warning in answer["warnings"]:
        lines.append(f"Warnung: {warning}")
    return lines


def verdict_lines(answer: dict, prefix: str, suffix: str, seed_key: str, connected_key: str,
                  meeting_key: str) -> list[str]:
    verdict, counts = answer["verdict"], answer["counts"]
    lines = []
    if verdict["groups"] == 1 and counts["seeds"] >= 2:
        islands = verdict[seed_key + suffix]
        if islands == 1:
            lines.append(prefix + "die Saat-Aussagen hängen zusammen: alle verketteten liegen in einer Insel.")
        elif islands == 0:
            lines.append(prefix + "keine Saat-Aussage hat eine Verbindung.")
        else:
            lines.append(prefix + f"die Saat-Aussagen sind getrennt: sie liegen in {islands} Inseln.")
    if verdict["groups"] >= 2:
        names = " und ".join(group["name"] for group in answer["groups"])
        if verdict[connected_key + suffix]:
            lines.append(
                f"{prefix}{names} hängen zusammen: {verdict[meeting_key + suffix]} Insel(n) "
                "enthalten Saat jeder Gruppe."
            )
        else:
            lines.append(f"{prefix}{names} sind getrennt: keine Insel enthält Saat jeder Gruppe.")
    return [line[0].upper() + line[1:] for line in lines]


def register(subparsers) -> None:
    parser = subparsers.add_parser(
        "chains",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("seeds", nargs="*", metavar="id", help="seed statements by exact id")
    parser.add_argument(
        "--ask",
        nargs="+",
        action="append",
        metavar="WORD",
        help="a question whose hits are seeds, as `ask` finds them by words (OR); "
        "repeatable, each question one group",
    )
    parser.add_argument("--and", dest="all_words", action="store_true",
                        help="with --ask: every word must match")
    parser.add_argument("--all", action="store_true",
                        help="with --ask: parked and rejected statements too")
    parser.add_argument("--json", action="store_true", help="the net as JSON")
    parser.add_argument("--html", action="store_true",
                        help="write the page into --out and print its path")
    parser.add_argument(
        "--out",
        default=None,
        help="directory for --html (default: <paths.cache>/aussagewerk from the profile)",
    )
    parser.set_defaults(handler=run)


def run(args) -> int:
    store = store_module.load_store(Path(args.store))
    store.require_unique_ids()
    try:
        groups, warnings = seed_groups(store, args)
    except argparse.ArgumentTypeError as error:
        raise store_module.StoreError(str(error)) from error
    answer = net(store, groups, warnings)
    out = Path(args.out) if args.out else profile.cache_dir()
    page = chains_view.write_page(answer, out) if args.html else None
    if args.json:
        if page is not None:
            answer["page"] = str(page)
        print(presenter.dumps(answer, True))
        return 0
    for line in render(answer):
        print(line)
    if page is not None:
        print(page)
    return 0
