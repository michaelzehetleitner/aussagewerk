"""ask — the store answers a question.

Which act this realizes: none.  Reading the store is not an act (L4); it
changes nothing.  Which seam: the last row of L5's table and its section
"Who answers questions" — the Aussagewerk answers, to Owner and to research
threads, from the discussable set: statements on a term or topic with their
Belege and printed pages, marked proposed, attested or conjectured; the notes
on them; the negative findings.  L5 calls this "the arrow of the loop still
missing"; this is the first slice of it.

The default is the discussable set (L2): proposed, attested, corrected,
conjectured.  Parked and rejected are kept but out, and --all shows them,
because the store is transparent about which is which.

Nothing here alters a record's wording.  A long quote is trimmed for the
screen and the trim is marked with an ellipsis; --full prints it whole.

What a hit looks like is not decided here: every hit is the full statement
object of door/presenter.py, the same one `statement show` and `derivation`
return, with its directly linked statements as compact previews, each link
read from this statement's side, and its whole chain named.  --depth
expands linked statements into full objects too.  What is searched is
unchanged: the sentence and the labels of its index terms, the Beleg quotes
only with --quotes; segmentations are shown, never searched.

How a word is searched: at a word start, over light stems (door/stem.py), so
«Solidarität» finds «solidarisch» and «ich» no longer hides in «Sicherheit».
A word that finds no word start anywhere in a statement falls back to the old
casefolded substring test, but only from six characters on, so that closed
compounds («Gruppensolidarität» for «Solidarität») still answer while short
words cannot slip back inside longer ones.  A hit that rests on that fallback
is marked.  So is a word of four characters or more found as the head of a
closed compound — «Angst» at the end of «Existenzangst» — provided at least
three characters stand before it, which keeps «macht» out of «gemacht».

Several words are joined by OR unless --and says otherwise: a statement is a
hit when any of the words matches it.  The hits are ranked by how many of the
words they carry, most first, then by the rarity of what they carry (the same
document frequencies as below), then in reading order; each hit names the
words it carries.  A question of two words or more always reports how often
each word matches on its own, so that a zero — above all a zero under --and —
can be read for what it is: no statement carries all the words together, not
necessarily that none carries any.

With --and every word must match.  Such a question of two or more words also
reports its near hits: statements that match all words but one.  They stand after the full hits, in their own
section, each naming the word it misses, and they never count as hits: the
summary, the JSON `count` and the JSON `roots` are the full hits alone.

Near hits are many — on the real store a common word brings scores of them —
so they are ranked and capped.  Ranked by what they say: every word gets its
document frequency over the statements the question looked at, and the near
hit that carries the rarer words stands first (the sum of the frequencies of
its matched words, smallest first; with two words that is simply "misses the
common word first").  Capped at ten unless --near says otherwise, and the
total found is always reported.  --limit is the hits' cap and touches no near
hit; --near is the near hits' and touches no hit.
"""

from __future__ import annotations

import argparse

from . import index as index_module
from . import presenter, profile
from . import stem as stem_module
from . import store as store_module
from .presenter import (  # noqa: F401  (kept importable from ask)
    QUOTE_LIMIT,
    author_words,
    indent,
    is_table_beleg,
    pages,
    render_beleg,
    render_negative,
    render_table_beleg,
    trim,
)
from .store import Statement, Store, StoreError, id_sort_key, status_sort_key

HELP = "answer a question from the discussable set"
DESCRIPTION = """\
Answer a question from the store: the statements whose sentence — or one of
the terms indexed on it — carries any of the given words (every one with
--and), with their Belege and
printed pages, their notes and their negative findings.

A word is matched at a word start over a light stem, so «Solidarität» finds
«solidarisch» and «Gruppe» finds «Gruppen», while «ich» no longer matches
inside «Sicherheit».  A word of six characters or more that finds no word
start in a statement falls back to the old case-insensitive substring test, so
a closed compound still answers; such a hit is marked.  A word of four
characters or more is also found as the head of a closed compound («Angst» in
«Existenzangst»), marked the same way.  Several words are joined by OR: the
hits carrying more of them come first, each naming the words it carries, and
every word's own count is reported.  With --and and two words or
more, the statements that match all words but one follow as near hits, named
with the word they miss; they are not counted as hits.  The near hits carrying
the rarest words come first, ten of them are shown (--near N for more or none)
and how many were found is always said.

A derived statement
shows the statements it was derived from instead of a Beleg, and any statement
something was derived FROM shows which — computed at read time, never stored.

Every hit is a full statement object: its best segmentation (a draft stays
marked draft), its terms with their labels, its Belege with their stored
verification, and every statement an explicit stored link names, as a compact
preview (id, wording, status, link type, direction, and how the link reads from
this side: abgeleitet aus / daraus abgeleitet, gestützt durch / stützt,
widerspricht / widersprochen durch, qualifiziert / qualifiziert durch).  Every
hit also names its whole chain: what it rests on, what rests on it, what else
is linked to it however many steps away, and how many steps that reaches.
--depth N expands the linked statements N steps into full objects; a shared
statement appears once.

The act: none.  Reading the store is not an act (L4).
The seam: "Who answers questions" (L5) — the Aussagewerk answers Owner and the
research threads from the discussable set: proposed, attested, corrected and
conjectured.  Parked and rejected are kept but out of that set; --all shows
them too, marked.
"""


def haystack(store: Store, statement: Statement, quotes: bool = False) -> str:
    """What a word is searched in: the sentence and the labels of its terms.

    The term index is the retrieval side (L2), so a statement carrying the
    term «Sicherheits-Sollwert» is found by that word even when the sentence
    words it differently.

    With `quotes`, the Beleg quotes join the haystack: the source's own
    wording, which is a different question — what the literature says, rather
    than what the store asserts about it.  It is off by default because a hit
    in a quote is not a hit in a statement, and the two must not blur.
    """
    parts = [statement.text]
    parts += [label for _, label in store.term_labels(statement)]
    if quotes:
        parts += [
            beleg["quote"]
            for beleg in statement.belege
            if isinstance(beleg.get("quote"), str)
        ]
    return " ".join(parts).casefold()


FALLBACK_MIN = 6
"""From this length on, a word may fall back to the substring test.

Shorter words are the ones that used to hide inside longer ones — «ich» in
«Sicherheit», «macht» in «gemacht» — and the fallback would hand them straight
back.  Six characters keep «Sollwert» and «Solidarität» finding their closed
compounds while «macht» (five) stays at word starts.
"""


def match_kinds(
    store: Store, statement: Statement, words: list[str], quotes: bool = False
) -> dict[str, str | None]:
    """Per given word how it matched this statement: "stem", "substring", None.

    "stem": every part of the word stands at the start of a word of the
    haystack, over the light stems of door/stem.py.  "substring": it stands
    nowhere at a word start, but is long enough to be looked for inside the
    words, as the search did before.  None: it is not there.
    """
    text = haystack(store, statement, quotes)
    forms = stem_module.forms(text)
    found: dict[str, str | None] = {}
    for word in words:
        parts = stem_module.leaf_tokens(word)
        if parts and all(stem_module.starts_a_word(part, forms) for part in parts):
            found[word] = "stem"
            continue
        # The head of a closed compound, «Angst» in «Existenzangst»: inside a
        # word all the same, so it carries the same mark as the fallback.
        if parts and all(
            stem_module.starts_a_word(part, forms) or stem_module.ends_a_word(part, forms)
            for part in parts
        ):
            found[word] = "substring"
            continue
        folded = word.casefold()
        if len(folded) >= FALLBACK_MIN and folded in text:
            found[word] = "substring"
            continue
        found[word] = None
    return found


def matches(
    store: Store, statement: Statement, words: list[str], quotes: bool = False
) -> bool:
    """All given words, at a word start or, long enough, as substrings."""
    if not words:
        return True
    return all(kind is not None for kind in match_kinds(store, statement, words, quotes).values())


def matches_any(
    store: Store, statement: Statement, words: list[str], quotes: bool = False
) -> bool:
    """At least one of the given words, matched as `matches` matches them."""
    if not words:
        return True
    return any(kind is not None for kind in match_kinds(store, statement, words, quotes).values())


def matched_only_in_quote(
    store: Store, statement: Statement, words: list[str], all_words: bool = True
) -> bool:
    """The words are in a Beleg quote and not in the sentence or its terms.

    With `all_words` the statement itself lacks some word; without it (OR),
    the statement itself carries none of them.
    """
    test = matches if all_words else matches_any
    return not test(store, statement, words) and test(store, statement, words, quotes=True)


def resolve_home(store: Store, name: str) -> str:
    """A home file by its full store-relative path or by its bare name."""
    if name in store.homes:
        return name
    hits = [home for home in store.homes if home.rsplit("/", 1)[-1] == name]
    if len(hits) == 1:
        return hits[0]
    raise StoreError(
        f"no home file {name!r} in this store. Home files: " + ", ".join(store.homes)
    )


def candidates(
    store: Store,
    show_all: bool = False,
    status: str | None = None,
    home: str | None = None,
) -> list[Statement]:
    """The statements a question may look at, before the words are applied."""
    if status is not None and status not in store.statuses:
        raise StoreError(
            f"unknown status {status!r}. The vocabulary is: " + ", ".join(store.statuses)
        )
    home_path = resolve_home(store, home) if home else None
    chosen = []
    for statement in store.statements:
        if status is not None:
            if statement.status != status:
                continue
        elif not show_all and not statement.discussable:
            continue
        if home_path is not None and statement.home != home_path:
            continue
        chosen.append(statement)
    return chosen


def reading_order(statements: list[Statement]) -> list[Statement]:
    """Reading order: status first, then id."""
    return sorted(
        statements, key=lambda s: (status_sort_key(s.status), id_sort_key(s.id))
    )


NEAR_DEFAULT = 10
"""How many near hits are shown unless --near says otherwise.

Against the real store a two-word question has scores of near hits — every
statement carrying either word — and an uncapped list drowns the answer it is
supposed to stand behind.  The total is always reported, so nothing is hidden.
"""


def search(
    store: Store,
    words: list[str],
    show_all: bool = False,
    status: str | None = None,
    home: str | None = None,
    limit: int | None = None,
    quotes: bool = False,
    near_limit: int | None = NEAR_DEFAULT,
    all_words: bool = True,
) -> dict:
    """The full hits, the near hits and how every word matched.

    With `all_words` false (the command's default, OR) a hit carries at
    least one word; hits are ranked by how many words they carry, then by
    the rarity of those words, then in reading order, and there are no near
    hits.  `word_counts` is every word's own count over the candidates.

    A near hit matches all words but exactly one, and only a question of two
    words or more has any: with a single word, "all but one" would be every
    statement in the store.

    Near hits are ranked by how much they say.  Each word gets its document
    frequency over the candidate set — in how many statements it matched at
    all — and a near hit is worth the rarity of what it matched: the ranking
    key is the sum of the frequencies of its matched words, smallest first.
    With two words that is exactly "missing the common word comes first",
    because the near hit that misses the common word is the one that carries
    the rare one; with three or more it keeps the same sense without a second
    rule.  Ties fall back to reading order: status, then id.

    --limit governs the full hits, as it always did.  --near governs the near
    hits alone, and `near_total` reports how many there were before the cap.
    """
    frequency: dict[str, int] = {word: 0 for word in words}
    full: list[Statement] = []
    near: list[tuple[Statement, str]] = []
    how: dict[str, dict[str, str | None]] = {}
    for statement in candidates(store, show_all, status, home):
        kinds = match_kinds(store, statement, words, quotes) if words else {}
        for word, kind in kinds.items():
            if kind is not None:
                frequency[word] += 1
        missing = [word for word, kind in kinds.items() if kind is None]
        if not all_words and words:
            if len(missing) < len(words):
                full.append(statement)
                how[statement.id] = kinds
            continue
        if not missing:
            full.append(statement)
            how[statement.id] = kinds
        elif len(missing) == 1 and len(words) >= 2:
            near.append((statement, missing[0]))
            how[statement.id] = kinds

    def informativeness(pair: tuple[Statement, str]) -> tuple:
        statement, missing_word = pair
        carried = sum(
            frequency[word]
            for word, kind in how[statement.id].items()
            if kind is not None
        )
        return (carried, status_sort_key(statement.status), id_sort_key(statement.id))

    if all_words or not words:
        full = reading_order(full)
    else:
        def carried(statement: Statement) -> tuple:
            kinds = how[statement.id]
            found = [word for word, kind in kinds.items() if kind is not None]
            return (
                -len(found),
                sum(frequency[word] for word in found),
                status_sort_key(statement.status),
                id_sort_key(statement.id),
            )
        full.sort(key=carried)
    near.sort(key=informativeness)
    near_total = len(near)
    if limit is not None and limit >= 0:
        full = full[:limit]
    if near_limit is not None and near_limit >= 0:
        near = near[:near_limit]
    how = {
        statement.id: how[statement.id]
        for statement in full + [pair[0] for pair in near]
    }
    return {
        "hits": full,
        "near": near,
        "near_total": near_total,
        "match": how,
        "word_counts": frequency,
    }


def select(
    store: Store,
    words: list[str],
    show_all: bool = False,
    status: str | None = None,
    home: str | None = None,
    limit: int | None = None,
    quotes: bool = False,
) -> list[Statement]:
    """The statements a question selects, in reading order: the full hits."""
    return search(store, words, show_all, status, home, limit, quotes, all_words=True)["hits"]


# --- rendering --------------------------------------------------------------


def render(
    store: Store,
    statement: Statement,
    full: bool,
    matched_in_quote: bool = False,
    reader: presenter.Reader | None = None,
) -> list[str]:
    """One hit, as Owner reads it: the presenter's statement object as text."""
    reader = reader or presenter.Reader(store)
    node = reader.answer([statement.id])["nodes"][0]
    return presenter.render_node(node, full, matched_in_quote)


def substring_words(kinds: dict[str, str | None] | None) -> list[str]:
    """The words of a hit that only the substring fallback found."""
    return [word for word, kind in (kinds or {}).items() if kind == "substring"]


def hit_note(
    kinds: dict[str, str | None] | None,
    missing: str | None = None,
    carried: bool = False,
) -> str | None:
    """The line's mark: what is missing or carried, what rests on the fallback."""
    marks = []
    if carried and kinds and len(kinds) >= 2:
        found = [word for word, kind in kinds.items() if kind is not None]
        marks.append(
            f"{len(found)} of {len(kinds)} words: " + ", ".join(repr(w) for w in found)
        )
    if missing is not None:
        marks.append(f"near hit · missing {missing!r}")
    fallback = substring_words(kinds)
    if fallback:
        marks.append("inside a word: " + ", ".join(repr(word) for word in fallback))
    return " · ".join(marks) or None


def near_shown(value: str) -> int:
    """An argparse value for how many near hits to show: 0 or more."""
    try:
        shown = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("--near must be a whole number") from error
    if shown < 0:
        raise argparse.ArgumentTypeError("--near must be 0 or greater")
    return shown


def near_count(total: int, shown: int) -> str:
    """How many near hits there are, and how many of them stand here."""
    if shown >= total:
        return f"{total} near hits"
    return f"{total} near hits, {shown} shown (--near N for more)"


def count_words(
    store: Store, statements: list[Statement], words: list[str], quotes: bool = False
) -> dict[str, int]:
    """In how many of these statements each word matches on its own."""
    counts = {word: 0 for word in words}
    for statement in statements:
        for word, kind in match_kinds(store, statement, words, quotes).items():
            if kind is not None:
                counts[word] += 1
    return counts


def word_count_line(counts: dict[str, int]) -> str:
    """How often each word matches on its own, over what was searched."""
    return "each word on its own: " + " · ".join(
        f"{word!r} {count}" for word, count in counts.items()
    )


def summary(hits: list[Statement], show_all: bool, status: str | None) -> str:
    counts: dict = {}
    for hit in hits:
        counts[hit.status] = counts.get(hit.status, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: status_sort_key(kv[0]))
    per = " · ".join(f"{name} {count}" for name, count in ordered) or "nothing"
    if status is not None:
        scope = f"status {status} only"
    elif show_all:
        scope = "all statuses, parked and rejected included"
    else:
        scope = "discussable set only (--all adds parked and rejected)"
    return f"{len(hits)} statements · {per} · {scope}"


# --- the command ------------------------------------------------------------


def register(subparsers) -> None:
    """Add the ask command to the door's command line."""
    parser = subparsers.add_parser(
        "ask",
        help=HELP,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "words", nargs="+",
        help="any word may match (OR); with --and every word must (case-insensitive)",
    )
    parser.add_argument(
        "--and", dest="all_words", action="store_true",
        help="every word must match (AND); near hits, all words but one, follow. "
        "Without it any word matches (OR), hits carrying more words first",
    )
    parser.add_argument("--all", action="store_true", help="include parked and rejected statements")
    parser.add_argument("--status", help="only this status")
    parser.add_argument("--file", help="only this home file, by name or store-relative path")
    parser.add_argument("--limit", type=int, help="stop after this many hits")
    parser.add_argument(
        "--near",
        type=near_shown,
        default=NEAR_DEFAULT,
        help=f"with --and: how many near hits to show; 0 shows none. The total "
        f"found is always reported (default: {NEAR_DEFAULT})",
    )
    parser.add_argument("--quotes", action="store_true",
                        help="search the Beleg quotes too; a hit found only there is marked")
    parser.add_argument(
        "--depth",
        type=presenter.nonnegative_depth,
        default=0,
        help="link steps to expand into full statement objects; 0 shows linked "
        "statements as previews only (default: 0)",
    )
    parser.add_argument("--full", action="store_true", help="print quotes untrimmed")
    parser.add_argument(
        "--mode",
        choices=("words", "lexical", "semantic", "hybrid"),
        default="words",
        help="words (default): any word matches (OR), most words first; with --and "
        "every word must, reading order, near hits; "
        "lexical: the same words through the index, ranked by weight (BM25), "
        "any word or with --and every word; "
        "semantic: by meaning, through the embeddings, no word needs to match; "
        "hybrid: both fused. The ranked modes show 20 hits unless --limit says "
        "otherwise and refresh the index first when the store changed",
    )
    parser.add_argument(
        "--also",
        action="append",
        default=[],
        metavar="PHRASING",
        help="another phrasing of the question for the meaning side of semantic and "
        "hybrid — the English wording beside the German one, say; repeatable. "
        "Each phrasing is embedded and a statement ranks by its best. The words "
        "themselves are still what the word side must find",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="the answer as JSON: query, count, roots, near_hits, near_hits_total, "
        "match, depth, nodes, edges, warnings "
        "(door/presenter.py documents the statement object)",
    )
    parser.set_defaults(handler=run)


RANKED_DEFAULT = 20
"""How many hits a ranked mode shows unless --limit says otherwise.

A ranking has no natural end — by meaning every statement is some distance
from the question — so the list must stop somewhere, and the Belegwerk's
twenty is a page Owner can read.
"""


def ranked_note(hit: index_module.Ranked) -> str:
    """The head line of a ranked hit: where it stands on which list."""
    parts = []
    if hit.lexical_rank is not None:
        parts.append(f"words {hit.lexical_rank}")
    if hit.semantic_rank is not None:
        parts.append(f"meaning {hit.semantic_rank}")
    if hit.fallback:
        parts.append("inside a word: " + ", ".join(repr(word) for word in hit.fallback))
    return " · ".join(parts)


def run_ranked(args, store: Store) -> int:
    """`ask --mode lexical|semantic|hybrid`: the index answers, ranked."""
    root = args.store
    allowed = candidates(store, args.all, args.status, args.file)
    if args.also and args.mode == "lexical":
        raise StoreError("--also is for the meaning side: use --mode semantic or hybrid")
    if args.mode in ("semantic", "hybrid"):
        index_module.require_embeddings()
    done = index_module.refresh(root, store, embed=args.mode != "lexical")
    limit = RANKED_DEFAULT if args.limit is None else args.limit
    answer = index_module.search(
        root,
        store,
        args.words,
        args.mode,
        allowed,
        limit,
        quotes=args.quotes,
        fallback=lambda statement: match_kinds(store, statement, args.words, args.quotes),
        also=args.also,
        all_words=args.all_words,
    )
    hits = answer.hits
    statements = [store.by_id[hit.id] for hit in hits]
    # The word side's own counts, so that a zero can be read (see the brief).
    word_counts = (
        count_words(store, allowed, args.words, args.quotes)
        if args.mode != "semantic" and len(args.words) >= 2
        else None
    )
    counts_line = word_count_line(word_counts) if word_counts else None
    quote_only = (
        {
            s.id
            for s in statements
            if matched_only_in_quote(store, s, args.words, args.all_words)
        }
        if args.quotes
        else set()
    )
    read = presenter.Reader(store).answer([hit.id for hit in hits], args.depth)
    read["roots"] = [hit.id for hit in hits]
    cost = (
        f"query embedding {answer.query_tokens} tokens · ${answer.query_spend_usd:.6f}"
        if answer.query_tokens
        else None
    )
    if args.json:
        payload = {
            "query": {
                "words": list(args.words),
                "and": args.all_words,
                "mode": args.mode,
                "also": list(args.also),
                "all": args.all,
                "status": args.status,
                "file": args.file,
                "limit": limit,
                "quotes": args.quotes,
                "depth": args.depth,
                "full": args.full,
            },
            "count": len(hits),
            "roots": read["roots"],
            "ranking": [
                {
                    "id": hit.id,
                    "score": hit.score,
                    "lexical_rank": hit.lexical_rank,
                    "semantic_rank": hit.semantic_rank,
                    "inside_a_word": hit.fallback,
                }
                for hit in hits
            ],
            "index": {
                "rebuilt": done.rebuilt,
                "embedded": done.embedded,
                "index_tokens": done.tokens,
                "query_tokens": answer.query_tokens,
                "model": index_module.read_embedding_model(),
                "provider": profile.embeddings(),
                "index_spend_usd": done.spend_usd,
                "query_spend_usd": answer.query_spend_usd,
            },
            "depth": read["depth"],
        }
        if word_counts is not None:
            payload["word_counts"] = word_counts
        if args.quotes:
            payload["matched_only_in_quote"] = sorted(quote_only)
        payload.update(nodes=read["nodes"], edges=read["edges"], warnings=read["warnings"])
        print(presenter.dumps(payload, args.full))
        return 0
    if done.rebuilt or done.embedded:
        print(
            f"index refreshed: {done.statements} statements · {done.embedded} embedded · "
            f"{done.tokens} tokens · ${done.spend_usd:.4f}"
        )
        print()
    nodes = {node["id"]: node for node in read["nodes"]}
    if not hits:
        print(f"no statements for {' '.join(repr(w) for w in args.words)} by {args.mode}")
        print(summary(statements, args.all, args.status))
        if counts_line:
            print(counts_line)
        if cost:
            print(cost)
        return 0
    for hit in hits:
        for line in presenter.render_node(
            nodes[hit.id], args.full, hit.id in quote_only, args.depth, note=ranked_note(hit)
        ):
            print(line)
        print()
    linked = [node for node in read["nodes"] if node["distance"] > 0]
    if linked:
        print(f"Linked statements, up to {args.depth} link steps from the hits:")
        print()
        for node in linked:
            for line in presenter.render_node(node, args.full, depth=args.depth):
                print(line)
            print()
    print(summary(statements, args.all, args.status) + f" · ranked by {args.mode}, top {limit}")
    if counts_line:
        print(counts_line)
    if quote_only:
        print(
            f"{len(quote_only)} of them matched only in a Beleg quote, not in the "
            f"statement itself"
        )
    if cost:
        print(cost)
    for line in presenter.render_warnings(read):
        print(line)
    return 0


def run(args) -> int:
    root = args.store
    store = store_module.load_store(root)
    store.require_unique_ids()
    if args.mode != "words":
        return run_ranked(args, store)
    if args.also:
        raise StoreError("--also is for the meaning side: use --mode semantic or hybrid")
    found = search(
        store,
        words=args.words,
        show_all=args.all,
        status=args.status,
        home=args.file,
        limit=args.limit,
        quotes=args.quotes,
        near_limit=args.near,
        all_words=args.all_words,
    )
    hits = found["hits"]
    near = found["near"]
    near_total = found["near_total"]
    how = found["match"]
    word_counts = found["word_counts"]
    counts_line = word_count_line(word_counts) if len(args.words) >= 2 else None
    quote_only = (
        {
            hit.id
            for hit in hits
            if matched_only_in_quote(store, hit, args.words, args.all_words)
        }
        if args.quotes
        else set()
    )
    # The near hits are nodes too, so that a thread can read them; they are
    # not roots, because roots are the answer and they are not it.
    answer = presenter.Reader(store).answer(
        [hit.id for hit in hits] + [statement.id for statement, _ in near], args.depth
    )
    answer["roots"] = [hit.id for hit in hits]
    if args.json:
        payload = {
            "query": {
                "words": list(args.words),
                "and": args.all_words,
                "all": args.all,
                "status": args.status,
                "file": args.file,
                "limit": args.limit,
                "quotes": args.quotes,
                "depth": args.depth,
                "full": args.full,
            },
            "count": len(hits),
            "roots": answer["roots"],
            "near_hits": [
                {"id": statement.id, "missing": missing} for statement, missing in near
            ],
            "near_hits_total": near_total,
            "match": how,
            "word_counts": word_counts,
            "depth": answer["depth"],
        }
        if args.quotes:
            payload["matched_only_in_quote"] = [hit.id for hit in hits if hit.id in quote_only]
        payload.update(
            nodes=answer["nodes"], edges=answer["edges"], warnings=answer["warnings"]
        )
        print(presenter.dumps(payload, args.full))
        return 0
    nodes = {node["id"]: node for node in answer["nodes"]}
    if not hits and not near_total:
        # L4: silence asserts nothing.  Nothing found in what was searched.
        print("no statements match " + " ".join(repr(w) for w in args.words))
        print(summary(hits, args.all, args.status))
        if counts_line:
            print(counts_line)
        return 0
    if not hits:
        print(
            "no statement matches every word; "
            f"{near_count(near_total, len(near))}, all words but one:"
        )
        print()
    for hit in hits:
        for line in presenter.render_node(
            nodes[hit.id],
            args.full,
            hit.id in quote_only,
            args.depth,
            note=hit_note(how.get(hit.id), carried=not args.all_words),
        ):
            print(line)
        print()
    if hits and near:
        print("Near hits — all words but one:")
        print()
    if near:
        for statement, missing in near:
            for line in presenter.render_node(
                nodes[statement.id],
                args.full,
                False,
                args.depth,
                note=hit_note(how.get(statement.id), missing),
            ):
                print(line)
            print()
    linked = [node for node in answer["nodes"] if node["distance"] > 0]
    if linked:
        print(f"Linked statements, up to {args.depth} link steps from the hits:")
        print()
        for node in linked:
            for line in presenter.render_node(node, args.full, depth=args.depth):
                print(line)
            print()
    print(summary(hits, args.all, args.status))
    if counts_line:
        print(counts_line)
    if near_total:
        print(
            f"{near_count(near_total, len(near))} besides, matching all words but one"
        )
    if quote_only:
        print(
            f"{len(quote_only)} of them matched only in a Beleg quote, not in the "
            f"statement itself"
        )
    for line in presenter.render_warnings(answer):
        print(line)
    return 0
