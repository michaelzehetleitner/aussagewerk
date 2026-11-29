"""A statement composed in the Beleg viewer, entered on Owner's click.

The seam (L6): the viewer opens
`/neu#record=<base64url, no padding, of the UTF-8 JSON record>`.  The record
is the ingestion format (door/ingest.py) with exactly these keys: text,
text_lang, belege, origin.  The fragment never reaches the server; the page's
script decodes it (entry_page.py) and posts it here.

Two endpoints, both JSON, both behind the Werkbank's origin and header guard:

  POST /api/neu/pruefen    {"record": {...}}
      A read.  Every Beleg is re-verified through the Belegwerk's door with
      the door's own check (ingest.verify_beleg: cite at the recorded
      offsets), its work named from papers(), three sentences of context
      read around it (belege_view.fetch_context); the store is asked for
      statements with the same wording or with several of the sentence's
      words (ask.search, word mode: no index, no embeddings, no spend).
      A Beleg that does not verify blocks entry and says why; nothing is
      repaired.  Nothing is written.

  POST /api/neu/eintragen  {"record": {...}, "ziel": ..., "sitzung": ...}
      One act through the door's own functions, in-process:
        warteraum  a one-draft list into the waiting room, the code path of
                   `waiting submit --write` (waiting_submission), dry run
                   first; answers with the list's Werkbank link
        attested   `ingest --by OWNER_TOKEN` semantics (ingest.enter_records): dry run,
                   then the write given the dry run's plan; one act, one Dolt
                   commit, the backup after it; answers with the new id, read
                   back through the door's read function
        proposed   the same with `--status proposed`: Owner's hand, no ruling
      `sitzung` is the page's session token.  A second click on the same
      record in the same session returns the first result and performs no
      act; a second click naming another destination is refused.  Acts are
      serialized in this process, and store writes also under the waiting
      room's lock.

L5: the Werkbank enters a statement only on Owner's click at its screen;
his click is his say-so.  It owns nothing in the store: the door decides,
checks every Beleg again, and writes.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path

from door import ask, belege_view, domains, ingest, presenter, profile
from door import store as store_module
from door import stem as stem_module
from door.store import StoreError

# The hand-over: the ingestion format, and of it only what the viewer sends.
RECORD_KEYS = ("text", "text_lang", "belege", "origin")
ZIELE = ("warteraum", "attested", "proposed")
SOURCE_NAME = "werkbank-neu"
CONTEXT_SENTENCES = 3
SIMILAR_LIMIT = 6
SESSION = re.compile(r"^[A-Za-z0-9-]{8,80}$")
TITLE_LENGTH = 90
MEMO_SIZE = 200

# Function words long enough to pass the length rule; they say nothing about
# what a statement is about, so they are not asked for.
STOPWORDS = {
    "aber", "alle", "allem", "allen", "aller", "alles", "also", "andere", "anderen",
    "auch", "bereits", "damit", "dabei", "daher", "dann", "darauf", "dass", "dem",
    "denen", "denn", "deren", "derer", "dessen", "diese", "diesem", "diesen", "dieser",
    "dieses", "doch", "durch", "eine", "einem", "einen", "einer", "eines", "etwa",
    "etwas", "gegen", "haben", "hatte", "hatten", "ihre", "ihrem", "ihren", "ihrer",
    "immer", "indem", "jede", "jedem", "jeden", "jeder", "jedes", "kann", "keine",
    "können", "konnen", "mehr", "muss", "müssen", "mussen", "nach", "nicht", "noch",
    "nur", "oder", "ohne", "schon", "sein", "seine", "seinem", "seinen", "seiner",
    "sich", "sind", "sofern", "solche", "sondern", "sowie", "über", "uber", "unter",
    "viel", "vom", "von", "wenn", "werden", "wird", "wobei", "wurde", "wurden",
    "zwischen", "about", "after", "also", "among", "because", "been", "being", "both",
    "could", "does", "from", "have", "into", "more", "most", "other", "over", "same",
    "should", "some", "such", "than", "that", "their", "them", "then", "there",
    "these", "they", "this", "those", "through", "under", "very", "were", "what",
    "when", "where", "which", "while", "will", "with", "would",
}
WORD_MIN = 5


class Refused(Exception):
    """An entry the door or the guard refuses; `status` is the HTTP answer."""

    def __init__(self, message: str, problems: list | None = None, status: int = 422):
        super().__init__(message)
        self.message = message
        self.problems = list(problems or [])
        self.status = status

    def body(self) -> dict:
        return {"ok": False, "error": self.message, "problems": self.problems}


# --- the record -------------------------------------------------------------


def record_problems(record, store, kinds: list[str]) -> list[str]:
    """Every refusal the handed-over record earns on its shape, in German where it is ours.

    The keys are the hand-over's four; a Beleg is required, because a
    statement composed from marked passages has them; everything else is the
    door's own check of the ingestion format (ingest.check_record, Owner's hand).
    """
    if not isinstance(record, dict):
        return ["Der Datensatz ist kein JSON-Objekt."]
    out = []
    unknown = sorted(set(record) - set(RECORD_KEYS))
    if unknown:
        out.append(
            "Unbekannte Felder in der Übergabe: " + ", ".join(unknown)
            + " — die Übergabe trägt nur " + ", ".join(RECORD_KEYS) + "."
        )
    belege = record.get("belege")
    if not isinstance(belege, list) or not belege:
        out.append("Kein Beleg: eine aus markierten Stellen gebaute Aussage trägt mindestens einen.")
    if unknown:
        return out
    out += ingest.check_record(record, 1, store_module.owner_token(), store, kinds)
    return out


def canonical(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# --- similar statements (information, never a decision) ---------------------


def content_words(text: str) -> list[str]:
    """The sentence's words worth asking for: long enough, not function words."""
    words, seen = [], set()
    for word in stem_module.leaf_tokens(text):
        if len(word) < WORD_MIN or word in STOPWORDS or word.isdigit():
            continue
        if word not in seen:
            seen.add(word)
            words.append(word)
    return words


def similar_statements(store, text: str) -> list[dict]:
    """Statements of the discussable set worded the same, or sharing several words.

    The same wording first (ingest would enter the sentence as a proposed
    merge beside it), then by how many of the sentence's words a statement
    carries (ask.search, word mode, OR, ranked).  A statement carrying fewer
    than two of the words, or fewer than a third of them, is not shown.
    """
    own = ingest.normalise_text(text)
    out, seen = [], set()
    for statement in store.statements:
        if statement.discussable and ingest.normalise_text(statement.text) == own:
            out.append({
                "id": statement.id, "status": statement.status, "text": statement.text,
                "mark": "same", "words": [], "note": "gleicher Wortlaut",
            })
            seen.add(statement.id)
    words = content_words(text)
    if not words:
        return out
    need = max(2, -(-len(words) // 3)) if len(words) > 1 else 1
    found = ask.search(store, words, all_words=False, near_limit=0)
    for statement in found["hits"]:
        if len(out) >= SIMILAR_LIMIT:
            break
        if statement.id in seen:
            continue
        carried = [w for w, kind in found["match"][statement.id].items() if kind is not None]
        if len(carried) < need:
            continue
        out.append({
            "id": statement.id, "status": statement.status, "text": statement.text,
            "mark": "near", "words": carried,
            "note": "gemeinsame Wörter: " + ", ".join(carried),
        })
        seen.add(statement.id)
    return out


# --- the check (a read) -----------------------------------------------------


def make_door(factory):
    """A door to the Belegwerk from the Werkbank's factory, or a refusal saying why not."""
    try:
        return factory()
    except Exception as error:  # the live client dials at construction
        raise Refused(f"Das Belegwerk antwortet nicht: {error}", status=503) from error


def open_door(factory):
    """The Belegwerk's door and the run's trace; every call of the check carries it."""
    door = make_door(factory)
    try:
        door, trace = ingest.open_belegwerk(door)
    except Exception as error:  # not running, refusing, or no trace
        raise Refused(f"Das Belegwerk antwortet nicht: {error}", status=503) from error
    try:
        door.trace = trace  # fetch_context's calls take the session's trace
    except AttributeError:
        pass
    return door, trace


def check_beleg(
    door, trace: str, beleg: dict, position: int, viewer: str, works: dict,
    domain: str = "research",
) -> dict:
    """One Beleg: the door's verification, its work, its context, where to see it."""
    from . import pages

    report = ingest.verify_beleg(door, trace, beleg, ingest.now())
    work = beleg.get("work")
    if not work and beleg.get("doc_id"):
        paper = ingest.paper_of(door, trace, beleg["doc_id"], works)
        work = ingest.work_from_paper(paper, domain) if paper else None
    context = belege_view.fetch_context(door, beleg, CONTEXT_SENTENCES)
    shown = dict(beleg, printed_pages=report.get("printed_pages") or [], work=work, context=context)
    part = belege_view.beleg_parts(shown)
    problems = []
    if not report["verified"]:
        problems.append(f"Beleg {position} ist nicht bestätigt: {report['reason']}")
    if not work:
        problems.append(
            f"Beleg {position}: das Belegwerk nennt kein Werk zu {beleg.get('doc_id')!r}"
        )
    return {
        "position": position,
        "doc_id": beleg.get("doc_id"),
        "text_start": beleg.get("text_start"),
        "text_end": beleg.get("text_end"),
        "quote": part["text"],
        "work": work,
        "printed_pages": report.get("printed_pages") or [],
        "pages": part["pages"],
        "verified": bool(report["verified"]),
        "reason": report.get("reason"),
        "badges": report.get("badges") or [],
        "context": {
            "pre": belege_view.flowing(context.get("pre") or ""),
            "post": belege_view.flowing(context.get("post") or ""),
            "problem": context.get("problem") or "",
        },
        "locator": part["locator"],
        "viewer_link": pages.viewer_link(viewer, beleg),
        "problems": problems,
    }


def check(root: Path, record, door_factory, viewer: str) -> dict:
    """POST /api/neu/pruefen: every Beleg checked, similar statements listed; no write."""
    store = store_module.load_store(root)
    kinds = ingest.load_kinds(root)
    problems = record_problems(record, store, kinds)
    result = {"ok": False, "blocked": True, "problems": problems, "belege": [], "similar": []}
    if problems:
        return result
    door, trace = open_door(door_factory)
    works: dict = {}
    for position, beleg in enumerate(record["belege"], 1):
        item = check_beleg(door, trace, beleg, position, viewer, works, domains.of_store(root))
        result["belege"].append(item)
        problems += item["problems"]
    result["similar"] = similar_statements(store, record["text"])
    result["trace"] = trace
    result["blocked"] = bool(problems)
    result["ok"] = not problems
    return result


# --- the act ----------------------------------------------------------------


def title_from(text: str) -> str:
    one_line = " ".join(text.split())
    if len(one_line) <= TITLE_LENGTH:
        return one_line
    cut = one_line[:TITLE_LENGTH].rsplit(" ", 1)[0]
    return cut + " …"


def list_request(record: dict, moment: datetime, similar: list) -> dict:
    """The waiting-submission request for a one-draft list: V1, Owner's proposal.

    The draft is the record as handed over (text, text_lang, belege, origin,
    as given) and the list fields the waiting room requires.  The similar
    statements the check found are offered at the Werkbank, never selected.
    """
    draft = {key: record[key] for key in RECORD_KEYS if key in record}
    owners = profile.genitive(store_module.owner_name())
    draft.update({
        "label": "V1",
        "proposed": store_module.owner_token(),
        "assessment": (
            f"Keine Einschätzung eines Agenten: {owners} Satz, im Beleg-Viewer aus markierten "
            "Stellen zusammengesetzt und an der Werkbank in den Warteraum gegeben."
        ),
        "similar": [
            {"id": item["id"], "mark": item["mark"], "note": item["note"]} for item in similar
        ],
    })
    return {
        "name": f"viewer-{moment:%Y%m%d-%H%M%S}",
        "title": title_from(record["text"]),
        "context": (
            f"Aus dem Beleg-Viewer an die Werkbank übergeben und auf {owners} Klick in den "
            f"Warteraum gegeben ({moment:%Y-%m-%d %H:%M})."
        ),
        "records": [draft],
    }


def to_waiting_room(bench, record: dict, door_factory) -> dict:
    from door import waiting_submission

    store = store_module.load_store(bench.root)
    request = list_request(record, datetime.now(), similar_statements(store, record["text"]))
    url = bench.url or waiting_submission.default_werkbank_url()
    dry = waiting_submission.publish_waiting_list(
        bench.root, request, write=False, door=make_door(door_factory), werkbank_url=url
    )
    if not dry["ok"]:
        raise Refused("Der Warteraum nimmt die Liste nicht an.", dry["problems"])
    done = waiting_submission.publish_waiting_list(
        bench.root, request, write=True, door=make_door(door_factory), werkbank_url=url
    )
    if not done["ok"] or not done.get("published"):
        raise Refused("Die Liste wurde nicht veröffentlicht.", done["problems"])
    return {
        "ok": True,
        "ziel": "warteraum",
        "liste": done["name"],
        "werkbank_url": done["werkbank_url"],
        "draft_url": done["drafts"][0]["werkbank_url"],
        "path": done["relative_path"],
        "warnings": done["warnings"],
    }


def entry_refusals(report: dict) -> list[str]:
    out = list(report["refusals"])
    for record in report["records"]:
        out += record["refusals"]
        for position, beleg in enumerate(record["belege"], 1):
            if not beleg["verified"]:
                out.append(f"Beleg {position} ist nicht bestätigt: {beleg['reason']}")
    return out


def read_back(root: Path, statement_id: str) -> dict:
    """The new statement as the door's read serves it (statement show)."""
    store = store_module.load_store(root)
    node = presenter.statements_answer(store, [statement_id], 0)["nodes"][0]
    if not node["available"]:
        raise StoreError(f"{statement_id} is not readable after the write")
    return {
        "id": node["id"],
        "status": node["status"],
        "text": node["text"],
        "statement_author": node["statement_author"],
        "origin": node["metadata"].get("origin"),
        "belege": [
            {
                "work": beleg.get("work"),
                "printed_pages": beleg.get("printed_pages") or [],
                "quote": beleg.get("quote"),
                "locator": beleg.get("locator"),
            }
            for beleg in node["belege"]
        ],
    }


def to_store(bench, record: dict, ziel: str, door_factory) -> dict:
    """attested or proposed: dry run, then the write given the dry run's plan."""
    from door.waiting_storage import lock_waiting_room

    status = "proposed" if ziel == "proposed" else None
    with lock_waiting_room(bench.root):
        dry = ingest.enter_records(
            bench.root, [record], by=store_module.owner_token(), status=status,
            source_name=SOURCE_NAME,
            door=make_door(door_factory),
        )
        refusals = entry_refusals(dry)
        if dry["failed"] or refusals:
            raise Refused("Die Tür nimmt die Aussage nicht an.", refusals)
        planned = dry["planned"]
        if not planned:
            again = next(
                (r["same_span_of"] for r in dry["records"] if r["same_span_of"]), None
            )
            raise Refused(
                f"Diese Aussage steht mit denselben Belegen schon als {again} im Aussagewerk; "
                "nichts eingetragen."
            )
        if ziel == "attested" and planned[0]["status"] != "attested":
            merge = planned[0].get("merge_candidate")
            raise Refused(
                f"Der Wortlaut steht schon als {merge} im Aussagewerk; die Tür trägt ihn nur "
                "als vorgeschlagene Zusammenführung ein, nicht attestiert. Wähle "
                "„vorgeschlagen“ oder den Warteraum."
            )
        done = ingest.enter_records(
            bench.root, [record], by=store_module.owner_token(), status=status,
            source_name=SOURCE_NAME,
            door=make_door(door_factory), write=True, expected=planned,
        )
    if done.get("changed") is not None:
        raise Refused(
            "Zwischen Probelauf und Eintrag hat sich geändert, was die Tür eintragen würde; "
            "nichts eingetragen. Bitte erneut prüfen.",
            [json.dumps(done["changed"], ensure_ascii=False)],
        )
    if not done["written"]:
        raise Refused("Die Tür hat nichts eingetragen.", entry_refusals(done))
    statement_id = next(r["id"] for r in done["records"] if r["action"] == "write")
    return {
        "ok": True,
        "ziel": ziel,
        "id": statement_id,
        "status": next(r["status"] for r in done["records"] if r["action"] == "write"),
        "commit": (done.get("commit") or {}).get("commit_hash"),
        "integrity": done.get("integrity"),
        "statement": read_back(bench.root, statement_id),
    }


class Entries:
    """The guard: one act per record and page session, acts one at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.memo: dict = {}

    def enter(self, bench, body, door_factory) -> dict:
        if not isinstance(body, dict):
            raise Refused("Die Anfrage ist kein JSON-Objekt.", status=400)
        unknown = sorted(set(body) - {"record", "ziel", "sitzung"})
        if unknown:
            raise Refused("Unbekannte Felder: " + ", ".join(unknown), status=400)
        ziel, sitzung, record = body.get("ziel"), body.get("sitzung"), body.get("record")
        if ziel not in ZIELE:
            raise Refused(f"ziel muss eines von {', '.join(ZIELE)} sein.", status=400)
        if not isinstance(sitzung, str) or not SESSION.match(sitzung):
            raise Refused("Die Seite hat keine gültige Sitzungskennung geschickt.", status=400)
        store = store_module.load_store(bench.root)
        problems = record_problems(record, store, ingest.load_kinds(bench.root))
        if problems:
            raise Refused("Der Datensatz ist nicht eintragbar.", problems, status=400)
        key = (sitzung, canonical(record))
        with self.lock:
            first = self.memo.get(key)
            if first is not None:
                if first["ziel"] != ziel:
                    raise Refused(
                        f"Diese Aussage ist in dieser Sitzung schon als „{first['ziel']}“ "
                        "übergeben worden; ein zweites Ziel ist ausgeschlossen. Seite neu "
                        "laden, wenn beides gewollt ist.",
                        status=409,
                    )
                return dict(first, wiederholt=True)
            try:
                if ziel == "warteraum":
                    result = to_waiting_room(bench, record, door_factory)
                else:
                    result = to_store(bench, record, ziel, door_factory)
            except StoreError as error:
                raise Refused(f"Die Tür hat abgelehnt: {error}") from error
            if len(self.memo) >= MEMO_SIZE:
                self.memo.pop(next(iter(self.memo)))
            self.memo[key] = result
            return dict(result, wiederholt=False)
