#!/usr/bin/env python3
"""Export a blind annotation task file from a staged inbox.

Two phases, because evidence must travel through Belegwerk rather than by
reading its store directly:

  plan   select the records and emit the passages that must be fetched
  build  assemble the task file from the fetched contexts

The agent runs the door between the two: read() for the context window,
cite() to byte-verify the span, per the store's rule 7.

Output shape is Contract E §E.1.1 of belegwerk-annotator, exactly nine keys
per record and nine keys per evidence object. Confidence, tier and origin never enter the task file — they go to
the key file, so the run stays blind and can still be scored afterwards.

Every path is relative to the store root (ruled 2026-08-31).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from door.profile import store_root

RECORD_KEYS = (
    "id text text_lang belege frage merge_candidate relevance topic provenance".split()
)
# Contract E §E.1.1: exactly NINE keys per evidence object. paper_id, pdf_page
# and geometry may be null — the check is shape-only — and stay null here until
# the fetch step carries the door's `cite … with_geometry` data through (and
# paper_id semantics are confirmed against the annotator's pdf-root). A file
# missing the keys is rejected at the annotator, not tolerated.
BELEG_KEYS = ("pre_context", "span", "post_context", "work", "printed_pages",
              "badges", "paper_id", "pdf_page", "geometry")


def norm_ws(text: str | None) -> str:
    """Collapse runs of whitespace — line wrapping differs between a range read and
    a stored quote; anything beyond that is a different passage."""
    return re.sub(r"\s+", " ", text or "").strip()


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise SystemExit(f"{path}:{number}: {error}") from error
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )


def anchor_index(root: Path, evidence: str) -> dict[str, dict]:
    """Evidence records carrying a full locator, keyed by anchor.

    Scoped to ONE Appendix-B file on purpose. E-anchors are numbered per source
    note, so E01 exists nine times over in this store pointing at seven
    different documents; resolving by name across all files binds a statement
    to whichever passage the glob happened to reach first. The pool's belege
    name their source note, and that note's Appendix B is this file.

    The store keys records three ways and puts doc_id in four places; a
    consumer that assumes one shape reports present evidence as missing.
    """
    index: dict[str, dict] = {}
    if not evidence:
        return index
    for path in [root / evidence]:
        for record in read_jsonl(path):
            anchor = (
                record.get("id")
                or record.get("evidence_id")
                or record.get("definition_evidence_id")
            )
            source = record.get("source") if isinstance(record.get("source"), dict) else {}
            doc_id = (
                record.get("doc_id")
                or (record.get("cite_args") or {}).get("doc_id")
                or (record.get("read_args") or {}).get("doc_id")
                or source.get("doc_id")
            )
            start, end = record.get("text_start"), record.get("text_end")
            if not anchor or not doc_id or start is None or end is None:
                continue
            index.setdefault(
                anchor,
                {
                    "anchor": anchor,
                    "doc_id": doc_id,
                    "text_start": start,
                    "text_end": end,
                    "quote": record.get("quote"),
                    "printed_pages": record.get("printed_pages") or [],
                    "from": str(path.relative_to(root)),
                },
            )
    return index


def self_locating(beleg: dict) -> dict | None:
    """A beleg that carries doc_id, offsets and the quote needs no Appendix B.

    This is the shape the harvest pools already use and the one Owner ruled for
    (2026-08-31): the reference resolves from its own content, so nothing
    depends on knowing which evidence file replaced which deleted source note.
    Its anchor is the locator itself, which cannot collide the way E-numbers do.
    """
    doc, start, end = beleg.get("doc_id"), beleg.get("text_start"), beleg.get("text_end")
    if not doc or start is None or end is None or not beleg.get("quote"):
        return None
    return {
        "anchor": f"{doc}:{start}-{end}",
        "doc_id": doc,
        "text_start": start,
        "text_end": end,
        "quote": beleg["quote"],
        "printed_pages": beleg.get("printed_pages") or [],
        "from": "the beleg itself",
    }


def candidates(root: Path, inbox: str, excluded: set[str], index: dict) -> list[dict]:
    """Unruled, supported records whose every Beleg resolves to a real passage."""
    kept = []
    for record in read_jsonl(root / inbox):
        if record["id"] in excluded or record.get("no_support_found"):
            continue
        belege = record.get("belege") or []
        if not belege:
            continue
        for b in belege:
            own = self_locating(b)
            if own is not None:
                b.setdefault("evidence_anchor", own["anchor"])
                index.setdefault(own["anchor"], own)
        if not all(b.get("evidence_anchor") in index for b in belege):
            continue
        # The inbox states the printed pages independently of the Appendix B
        # record. Disagreement means the anchor resolved to the wrong passage —
        # refuse it rather than put a mismatched Beleg in front of the operator.
        if any(
            (b.get("printed_pages") or [])
            and [str(x) for x in b["printed_pages"]]
            != [str(x) for x in index[b["evidence_anchor"]]["printed_pages"]]
            for b in belege
        ):
            continue
        kept.append(record)
    return kept


def stratify(rows: list[dict], strata: dict[str, int], seed: int) -> list[dict]:
    pools: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        pools[row.get("confidence")].append(row)
    rng = random.Random(seed)
    picked: list[dict] = []
    for level, wanted in strata.items():
        pool = sorted(pools.get(level, []), key=lambda r: r["id"])
        if len(pool) < wanted:
            raise SystemExit(
                f"stratum {level!r}: {wanted} wanted, only {len(pool)} available"
            )
        picked.extend(rng.sample(pool, wanted))
    picked.sort(key=lambda r: r["id"])
    return picked


def cmd_plan(args: argparse.Namespace) -> int:
    root = Path(args.store_root) if args.store_root else store_root()
    # A skip is not a decision. A skipped record was seen and stays proposed — the record was seen and could not be ruled on the material
    # shown, so it belongs back in the pool, not in the exclusion set. Excluding
    # every ruled id would have retired C-079 and D-014 from every future draw
    # for the one reason that is the pipeline's fault, not theirs: too little
    # context. They come back; what must change is the window, not the record.
    excluded: set[str] = set()
    returning: set[str] = set()
    for name in args.exclude_ruled or []:
        for ruling in read_jsonl(root / name):
            if ruling.get("response") == "skip":
                returning.add(ruling["id"])
            else:
                excluded.add(ruling["id"])
    excluded -= returning
    if returning:
        print(f"  returned to the pool (skip = seen, not decided): "
              f"{', '.join(sorted(returning))} — these need a wider context window")
    index = anchor_index(root, args.evidence)
    pool = candidates(root, args.inbox, excluded, index)
    strata = dict(
        (part.split("=")[0], int(part.split("=")[1])) for part in args.strata.split(",")
    )
    picked = stratify(pool, strata, args.seed)

    anchors = {}
    for record in picked:
        for beleg in record["belege"]:
            anchor = beleg["evidence_anchor"]
            entry = dict(index[anchor])
            entry["work"] = beleg.get("work")
            entry["printed_pages"] = beleg.get("printed_pages") or entry["printed_pages"]
            anchors[anchor] = entry

    plan = {
        "inbox": args.inbox,
        "evidence": args.evidence,
        "seed": args.seed,
        "strata": strata,
        "excluded_ruled": len(excluded),
        "pool_size": len(pool),
        "records": picked,
        "fetch": sorted(anchors.values(), key=lambda a: a["anchor"]),
    }
    (root / args.out).write_text(
        json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"pool {len(pool)} · picked {len(picked)} · passages to fetch {len(anchors)}")
    print(f"  strata: {dict(Counter(r['confidence'] for r in picked))}")
    print(f"  plan written: {args.out}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    root = Path(args.store_root) if args.store_root else store_root()
    plan = json.loads((root / args.plan).read_text(encoding="utf-8"))
    contexts = json.loads((root / args.contexts).read_text(encoding="utf-8"))
    # Verify exact source bytes and printed pages independently of the fetch.
    # A self-reported verification flag is insufficient evidence.
    # `verified` is self-reported by whoever fetched; this check is not.
    # For a pool whose belege carry their own locator there is no Appendix-B file;
    # the beleg IS the record, so the comparison is against what the store holds
    # for that passage. Either way the span is checked against a string this run
    # did not produce.
    if plan.get("evidence"):
        recorded = {
            r["id"]: r
            for r in read_jsonl(root / plan["evidence"])
            if isinstance(r, dict) and r.get("id")
        }
    else:
        recorded = {
            b["evidence_anchor"]: b
            for rec in plan["records"] for b in rec["belege"]
            if b.get("evidence_anchor")
        }

    task, key = [], []
    for record in plan["records"]:
        belege = []
        for beleg in record["belege"]:
            anchor = beleg["evidence_anchor"]
            fetched = contexts.get(anchor)
            if fetched is None:
                raise SystemExit(f"{record['id']}: no fetched context for {anchor!r}")
            if not fetched.get("verified"):
                raise SystemExit(f"{record['id']}: {anchor!r} is not byte-verified")
            source = recorded.get(anchor)
            if source is None:
                raise SystemExit(
                    f"{record['id']}: {anchor!r} has no record in {plan['evidence']}"
                )
            if norm_ws(fetched["span"]) != norm_ws(source.get("quote")):
                raise SystemExit(
                    f"{record['id']}: {anchor!r} span does not equal the recorded quote\n"
                    f"  fetched : {fetched['span'][:120]!r}\n"
                    f"  recorded: {(source.get('quote') or '')[:120]!r}"
                )
            pages_fetched = [str(p) for p in (fetched.get("printed_pages") or [])]
            pages_source = [str(p) for p in (source.get("printed_pages") or [])]
            if pages_source and pages_fetched != pages_source:
                raise SystemExit(
                    f"{record['id']}: {anchor!r} printed pages {pages_fetched} "
                    f"!= recorded {pages_source}"
                )
            belege.append(
                {
                    "pre_context": fetched["pre_context"],
                    "span": fetched["span"],
                    "post_context": fetched["post_context"],
                    "work": fetched["work"],
                    "printed_pages": [str(p) for p in fetched["printed_pages"]],
                    "badges": list(fetched.get("badges") or []),
                    "paper_id": fetched.get("paper_id"),
                    "pdf_page": fetched.get("pdf_page"),
                    "geometry": fetched.get("geometry"),
                }
            )
            assert set(belege[-1]) == set(BELEG_KEYS)
        item = {
            "id": record["id"],
            "text": record["text"],
            # schema.json: text_lang absent means German. Contract E §E.11.2 requires
            # the key, so the default is materialised here rather than left missing.
            "text_lang": record.get("text_lang") or "de",
            "belege": belege,
            "frage": None,
            # Identity is a separate annotation run (Contract E §E.20 (10)).
            "merge_candidate": None,
            "relevance": None,
            "topic": None,
            "provenance": args.provenance,
        }
        assert list(item) == RECORD_KEYS
        task.append(item)
        key.append(
            {
                "id": record["id"],
                "confidence": record["confidence"],
                "basis": record.get("confidence_basis"),
                "tier": record.get("tier"),
                "kind": record.get("kind"),
            }
        )

    write_jsonl(root / args.task_out, task)
    write_jsonl(root / args.key_out, key)
    # Test for the KEY, not the substring. "tier" occurs inside orientiert,
    # resultiert, konfrontiert and the word Tier itself — a substring test cries
    # wolf on every German sheet, and a check that always fires cannot report a
    # real leak.
    def keys_of(node) -> set[str]:
        if isinstance(node, dict):
            return set(node) | {k for v in node.values() for k in keys_of(v)}
        if isinstance(node, list):
            return {k for v in node for k in keys_of(v)}
        return set()

    # Allowlist, not denylist. A denylist is a guess about what a future pool
    # might carry: inbox_D alone holds thirteen fields, and confidence_basis,
    # speaker_proposed or tier would each have leaked by simply not being on
    # anyone's list. The contract fixes the key set exactly, so assert THAT and
    # anything unanticipated fails closed.
    leaked = sorted(keys_of(task) - set(RECORD_KEYS) - set(BELEG_KEYS))
    print(f"task file: {args.task_out} — {len(task)} items, "
          f"{sum(len(i['belege']) for i in task)} Belege")
    print(f"key file : {args.key_out} — {dict(Counter(k['confidence'] for k in key))}")
    print(f"blind check: leaked field names in task file: {leaked or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store-root", help="default: the profile's (door/profile.py)")
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="select records, list passages to fetch")
    plan.add_argument("--inbox", required=True)
    plan.add_argument("--evidence", default="",
                      help="Appendix-B file of the source note the pool's belege cite. "
                           "Omit for a pool whose belege carry doc_id, offsets and quote "
                           "themselves — those resolve without it.")
    plan.add_argument("--exclude-ruled", nargs="*", default=[])
    plan.add_argument("--strata", default="hoch=10,mittel=10,niedrig=10")
    plan.add_argument("--seed", type=int, default=1)
    plan.add_argument("--out", required=True)
    plan.set_defaults(func=cmd_plan)

    build = sub.add_parser("build", help="assemble the task file from fetched contexts")
    build.add_argument("--plan", required=True)
    build.add_argument("--contexts", required=True)
    build.add_argument("--task-out", required=True)
    build.add_argument("--key-out", required=True)
    build.add_argument("--provenance", required=True)
    build.set_defaults(func=cmd_build)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
