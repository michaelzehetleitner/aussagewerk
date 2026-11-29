#!/usr/bin/env python3
"""Apply an annotator rulings file to the records it judged.

The only path by which a status other than 'proposed' enters the store. It reads
Owner's rulings, finds each judged record, and writes his verdict onto it.

DRY RUN BY DEFAULT. Nothing is written without --write, because the one time a
ruling was applied by hand it was applied with a rule derived from four examples
and hit 157 records instead of 34. A tool does it the same way every time and
shows the list first.

The mapping is schema.json's ruling_map and nothing else:

    ja           -> attested
    korrigieren  -> corrected  (text replaced, the superseded wording kept)
    fehler_a     -> rejected, repair 'sentence'  (changing the sentence fixes it)
    fehler_b     -> rejected, repair 'beleg'     (a different Beleg fixes it)
    verwerfen    -> rejected, NO repair          (no error asserted; the ruling's
                                                  'grund' says why, and is required)
    park         -> parked, relevance 'niedrig'  (Owner's irrelevance verdict)
    skip         -> STAYS 'proposed'             (seen, not decided; returns to the pool)

Notes are NOT written onto records, as the owner ruled: they are meta — about classes
of defect, about tooling, about his agenda — and a per-record field buries them.
They are extracted for routing to checks/process_notes.jsonl and leads.jsonl,
which is a judgement call and stays Owner's.

Every path is relative to the store root (ruled 2026-08-31).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from door.profile import store_root

STATUS = {
    "ja": "attested",
    "korrigieren": "corrected",
    "fehler_a": "rejected",
    "fehler_b": "rejected",
    # As the owner ruled, a statement can be rejected without an error being
    # asserted — superseded by a better one, a mere example, not wanted.  It
    # names no repair, because there is nothing to repair, and its whole
    # content is the reason it carries.
    "verwerfen": "rejected",
    "park": "parked",
    "skip": "proposed",
}
REPAIR = {"fehler_a": "sentence", "fehler_b": "beleg"}

# The responses whose reason is not optional.  `grund` is free text on any
# ruling; on a `verwerfen` it is the verdict itself, so a ruling without one is
# refused rather than written.
GRUND_REQUIRED = ("verwerfen",)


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


def normalise(text: str) -> tuple[str, list[str]]:
    """Whitespace only, and say what was touched.

    Whitespace normalization may not change meaning. Collapsing runs of spaces cannot
    change meaning. Anything reaching a word does, so it is reported instead of
    performed — German capitalises its nouns and no rule here can tell a wrongly
    capitalised verb from a correctly capitalised noun.
    """
    done = []
    out = text
    if out != out.strip():
        out = out.strip()
        done.append("trimmed surrounding whitespace")
    if re.search(r"[ \t]{2,}", out):
        out = re.sub(r"[ \t]{2,}", " ", out)
        done.append("collapsed repeated spaces")
    return out, done


def split_lines(text: str) -> list[str]:
    """A multi-line correction is several propositions, not one long sentence.

    Each nonblank correction line represents one statement. Each line becomes its own record,
    all inheriting the corrected record's Belege — the same passage can carry
    several claims, which is already true everywhere else in the store.
    """
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def flags_for_review(text: str) -> list[str]:
    """Things a human should look at; never changed here."""
    out = []
    # No casing heuristic. German capitalises its nouns, so a mid-sentence capital
    # is the norm; flagging them produced fourteen warnings of which one was real,
    # and a check that always fires cannot report a real problem.
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store-root", help="default: the profile's (door/profile.py)")
    parser.add_argument("--rulings", required=True, help="the annotator's output, store-relative")
    parser.add_argument("--run", required=True, help="name of the run, recorded on each record")
    parser.add_argument("--write", action="store_true",
                        help="actually write; without it nothing is touched")
    args = parser.parse_args(argv)

    root = Path(args.store_root) if args.store_root else store_root()
    rulings = read_jsonl(root / args.rulings)
    by_id = {}
    for ruling in rulings:
        if ruling["id"] in by_id:
            raise SystemExit(f"{ruling['id']}: two rulings in one file — refusing")
        by_id[ruling["id"]] = ruling

    # find every judged record, wherever it is staged — in its HOME file only.
    # An underscore-prefixed inbox file is a derived draw pool (inbox/_moral_pool.jsonl
    # copies 199 records out of nine home inboxes and adds pre-draw confidence), so
    # every pooled id exists twice and the duplicate guard below would refuse the
    # whole rulings file. Verdicts belong on the home record; a pool is a frozen
    # snapshot whose exclusions travel via plan --exclude-ruled, never via status.
    # The guard stays: two HOME files claiming one id is still a real defect.
    files = sorted(
        p for p in (root / "inbox").glob("*.jsonl") if not p.name.startswith("_")
    ) + [root / "statements.jsonl"]
    located: dict[str, tuple[Path, dict]] = {}
    for path in files:
        if not path.exists():
            continue
        for record in read_jsonl(path):
            if isinstance(record, dict) and record.get("id") in by_id:
                if record["id"] in located:
                    raise SystemExit(f"{record['id']}: appears in two files — refusing")
                located[record["id"]] = (path, record)

    missing = sorted(set(by_id) - set(located))
    if missing:
        raise SystemExit(f"no record found for: {', '.join(missing)}")

    plan, notes, review = [], [], []
    for rid, ruling in by_id.items():
        path, record = located[rid]
        response = ruling["response"]
        if response not in STATUS:
            raise SystemExit(f"{rid}: unknown response {response!r}")

        before = record.get("status")
        change = {"id": rid, "file": path.name, "response": response,
                  "status": f"{before} -> {STATUS[response]}", "extra": []}

        if response == "korrigieren":
            corrected, touched = normalise(ruling["corrected_text"] or "")
            if not corrected:
                raise SystemExit(f"{rid}: korrigieren without corrected_text")
            parts = split_lines(corrected)
            if len(parts) > 1:
                change["extra"].append(
                    f"SPLIT into {len(parts)} propositions sharing this record's Belege "
                    f"({rid}, {', '.join(rid + chr(97 + n) for n in range(1, len(parts)))})"
                )
            else:
                change["extra"].append("text replaced, previous wording kept as text_original")
            change["extra"] += touched
            for flag in flags_for_review(corrected):
                review.append((rid, flag))
        grund = (ruling.get("grund") or "").strip()
        if response in GRUND_REQUIRED and not grund:
            raise SystemExit(
                f"{rid}: {response} without a grund — a rejection that asserts no "
                f"error is nothing but its reason"
            )
        if grund:
            change["extra"].append(f"grund '{grund}'")
        if response in REPAIR:
            change["extra"].append(f"repair '{REPAIR[response]}'")
        if response == "park":
            change["extra"].append("relevance 'niedrig'")
        if response == "skip":
            change["extra"].append("stays proposed; returns to the pool needing wider context")
        if ruling.get("note"):
            notes.append((rid, response, ruling["note"]))
        plan.append(change)

    for change in plan:
        extra = ("  · " + "; ".join(change["extra"])) if change["extra"] else ""
        print(f"  {change['id']:<8} {change['response']:<12} {change['status']:<24}{extra}")
    print(f"\n{len(plan)} records · {len(notes)} notes to route · {len(review)} wordings to look at")
    for rid, flag in review:
        print(f"    REVIEW {rid}: {flag}")

    if not args.write:
        print("\nDRY RUN — nothing written. Re-run with --write to apply.")
        return 0

    siblings: list[tuple[Path, dict]] = []
    for path in {p for p, _ in located.values()}:
        rows = read_jsonl(path)
        for record in rows:
            rid = record.get("id") if isinstance(record, dict) else None
            if rid not in by_id:
                continue
            ruling = by_id[rid]
            response = ruling["response"]
            if response == "korrigieren":
                record["text_original"] = record["text"]
                parts = split_lines(ruling["corrected_text"])
                record["text"] = normalise(parts[0])[0]
                for offset, part in enumerate(parts[1:], start=1):
                    sibling = dict(record)
                    sibling["id"] = f"{rid}{chr(97 + offset)}"
                    sibling["text"] = normalise(part)[0]
                    # Owner's own wording, from Owner's own ruling — the siblings carry
                    # the same status and the same ruling as the record they came
                    # from. Leaving them 'proposed' would say an agent proposed
                    # them and Owner has not seen them, and both halves are false.
                    sibling["status"] = STATUS[response]
                    sibling["ruling"] = {"run": args.run, "response": response,
                                         "ts": ruling["ts"]}
                    sibling["origin"] = (
                        f"Split aus {rid}: Owner's Korrektur in {args.run} kam als "
                        f"{len(parts)} Zeilen zurück. Belege unverändert von {rid}."
                    )
                    siblings.append((path, sibling))
            if response in REPAIR:
                record["repair"] = REPAIR[response]
            if (ruling.get("grund") or "").strip():
                record["grund"] = ruling["grund"].strip()
            if response == "park":
                record["relevance"] = ruling.get("relevance_override") or "niedrig"
            record["status"] = STATUS[response]
            record["ruling"] = {"run": args.run, "response": response, "ts": ruling["ts"]}
            if response != "skip":
                record["status_note"] = (
                    f"Owner {ruling['ts'][:10]}, {args.run}: {response}."
                    + (" Notiz getrennt geführt (siehe checks/)." if ruling.get("note") else "")
                )
        rows += [s for p, s in siblings if p == path]
        path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
        )
    if siblings:
        print(f"{len(siblings)} sibling propositions created from multi-line corrections: "
              f"{', '.join(s['id'] for _, s in siblings)}")
    print(f"\nwritten to {len({p for p, _ in located.values()})} files.")
    if notes:
        out = root / "checks" / f"_notes_to_route_{args.run}.jsonl"
        out.write_text("".join(
            json.dumps({"id": i, "response": r, "note": n}, ensure_ascii=False) + "\n"
            for i, r, n in notes), encoding="utf-8")
        print(f"{len(notes)} notes extracted for routing: {out.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
