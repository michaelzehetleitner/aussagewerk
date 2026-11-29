"""The Werkbank as a local service: pages on request, answers appended.

L6: a service on 127.0.0.1, every page made on request from the door's read
functions, nothing stored and nothing cached, so a page always shows the
store and the waiting room as they are.  L5: its own write is the answers
file beside a list (door/lists.py); the store is written only by the door.
Owner's new Fassung of a draft goes through the door's `waiting reword`
(door/waiting_wordings.py); on Owner's click on Eintragen at the Kontrollblick
the list's selection enters through the door's own function
(werkbank/list_entry.py); on Owner's click at /neu, a statement composed in the
Beleg viewer enters through the door's own functions (werkbank/entry.py).

Routes:
  GET  /                     the lists in the waiting room
  GET  /liste/<name>         one list, every draft in its current Fassung with its marks
  GET  /kontrolle/<name>     final review of the selected statements and evidence;
                             `?belege=alle` shows the whole selection and Eintragen
  GET  /neu                  a statement from the viewer, `#record=<base64url JSON>`
  POST /api/antwort/<name>   one answer on one draft, appended to the answers file
  POST /api/fassung/<name>   Owner's new Fassung of one draft, through waiting reword
  POST /api/alternative/<name> Owner's alternative to one draft, a new draft beside it
  POST /api/eintragen/<name> Owner's click on Eintragen: the selection shown enters, one act
  POST /api/neu/pruefen      the record's Belege checked, similar statements; no write
  POST /api/neu/eintragen    Owner's click: waiting room, attested or proposed, one act

Requests addressed to another host are refused, and an answer is taken only
as JSON with the X-Werkbank header from this origin: a page elsewhere in the
browser cannot write into the answers file.
"""

from __future__ import annotations

import json
import shlex
import sys
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from door import belege_view, domains, ingest, lists, persons, presenter, waiting, waiting_alternatives, waiting_wordings
from door import store as store_module
from door.store import StoreError

from . import entry, entry_page, list_entry, pages, review

MAX_BODY = 64 * 1024
MAX_RECORD_BODY = 512 * 1024
CONTEXT_SENTENCES = 3


class Werkbank:
    """What every request needs: the store's root, the viewer, the command to enter.

    `belegwerk` makes a door to the Belegwerk for the /neu endpoints (the live
    loopback client unless a test hands in its own); `url` is this service's
    own address, for the links a new list answers with.
    """

    def __init__(
        self, root: Path, viewer: str, door_script: Path, default_store: Path,
        belegwerk=None, url: str | None = None,
    ):
        self.root = Path(root).resolve()
        # The Werkbank is the owner's: it acts as the profile's person, and
        # names the store's other persons from its list (door/persons.py).
        persons.use(self.root)
        self.viewer = viewer
        self.door_script = door_script
        self.default_store = Path(default_store).resolve()
        self.belegwerk = belegwerk or ingest.live_door
        self.url = url
        self.entries = entry.Entries()
        self.list_entries = list_entry.ListEntries()

    # --- reading, through the door ------------------------------------------

    def list_path(self, name: str) -> Path:
        """A list by its file name; nothing outside the waiting room."""
        if not name or "/" in name or "\\" in name or name.startswith("."):
            raise StoreError(f"{name!r} is no file name in the waiting room")
        path = waiting.waiting_room(self.root) / name
        if not path.is_file() or waiting.kind_of(path) != waiting.HARVEST_NOTE:
            raise StoreError(f"{name} is no note in the waiting room")
        return path

    def read_list(self, name: str) -> dict:
        """The list as written, its answers now, and what entered before."""
        path = self.list_path(name)
        note = waiting.read_note(self.root, path)
        rows = [(r["line"], r["record"]) for r in note["records"] if r["record"] is not None]
        problems = list(note["problems"])
        problems += [
            f"Zeile {r['line']}: {', '.join(r['problems'])}" for r in note["records"] if r["problems"]
        ]
        if not lists.is_list(rows):
            raise StoreError(f"{name} is no list: not every draft has a label")
        problems += lists.check_labels(rows)
        drafts = [record for _, record in rows]
        by_label = {record["label"]: record for record in drafts}
        answers, answer_problems = lists.read_answers_for_list(path, by_label)
        wordings, wording_problems = waiting_wordings.read_wordings(
            waiting_wordings.wordings_path(path), by_label
        )
        from door.waiting_revision import read_list_changes, read_list_state

        changes = read_list_changes(path)
        return {
            "path": path,
            "title": note["title"],
            "drafts": drafts,
            "rows": rows,
            "by_label": by_label,
            "answers": answers,
            "wordings": wordings,
            "entered": lists.entered_labels(path),
            "problems": problems + answer_problems + wording_problems,
            "changes": changes,
            "state": read_list_state(path),
        }

    def overview_rows(self) -> tuple[list, int]:
        rows, others = [], 0
        for path in waiting.notes_in(self.root):
            if waiting.kind_of(path) != waiting.HARVEST_NOTE:
                if waiting.kind_of(path) not in (waiting.ANSWERS, waiting.WORDINGS):
                    others += 1
                continue
            note = waiting.read_note(self.root, path)
            records = [(r["line"], r["record"]) for r in note["records"] if r["record"] is not None]
            if not lists.is_list(records):
                others += 1
                continue
            by_label = {record["label"]: record for _, record in records}
            answers, _ = lists.read_answers_for_list(path, by_label)
            from door.waiting_revision import read_list_changes

            changes = read_list_changes(path)
            inactive = set(changes["replaced"]) | set(changes["closed"])
            entered = lists.entered_labels(path)
            rows.append(
                {
                    "name": path.name,
                    "title": note["title"],
                    "drafts": sum(label not in entered and label not in inactive for label in by_label),
                    "entered": len(entered),
                    "marked": sum(
                        1 for label, a in answers.items()
                        if a.get("enter") and label not in entered and label not in inactive
                    ),
                }
            )
        return rows, others

    def enter_command(self, path: Path, state: dict | None = None) -> str:
        """The door command an agent runs on Owner's separate instruction; the page runs none.

        With `state`, the write: the list state this page showed, so the
        command refuses when the list changed since (ingest --expected-state).
        """
        parts = ["python3", str(self.door_script)]
        if self.root != self.default_store:
            parts += ["--store", str(self.root)]
        parts += ["ingest", str(path), "--answers", "--by", store_module.owner_token()]
        if state is not None:
            parts += ["--write", "--expected-state", json.dumps(state, sort_keys=True)]
        return " ".join(shlex.quote(part) for part in parts)

    def list_view(self, name: str) -> dict:
        view = self.read_list(name)
        store = store_module.load_store(self.root)
        wanted = {
            item.get("id")
            for record in view["drafts"]
            for item in lists.read_statement_choices(record)
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        statements = {}
        for sid in sorted(wanted):
            if sid in store.by_id:
                node = presenter.statement_answer(store, sid, 0)["nodes"][0]
                statements[sid] = {
                    "status": node["status"], "text": node["text"], "author": node["statement_author"]
                }
        nodes = [
            {"belege": record.get("belege") or []}
            for label, record in view["by_label"].items()
            if label not in view["entered"]
            and label not in view["changes"]["replaced"]
            and label not in view["changes"]["closed"]
        ]
        belege_view.attach_contexts(
            nodes, CONTEXT_SENTENCES, domain=domains.of_store(self.root)
        )
        fassungen = {
            label: waiting_wordings.history(record, view["wordings"].get(label))
            for label, record in view["by_label"].items()
        }
        lapsed = {
            label
            for label in view["by_label"]
            if label not in view["entered"]
            and waiting_wordings.mark_lapsed(view["answers"].get(label), view["wordings"].get(label))
        }
        return {
            "name": name,
            "title": view["title"],
            "drafts": view["drafts"],
            "answers": view["answers"],
            "fassungen": fassungen,
            "alternatives": waiting_alternatives.alternatives_of(view["by_label"]),
            "detached": lists.detached_labels(view["answers"]),
            "lapsed": lapsed,
            "entered": view["entered"],
            "changes": view["changes"],
            "statements": statements,
            "viewer": self.viewer,
            "problems": view["problems"],
            "moment": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "enter_command": self.enter_command(view["path"]),
            "write_command": self.enter_command(view["path"], view["state"]),
        }

    def review_view(self, name: str, *, attested_only: bool = True) -> dict:
        from door.waiting_storage import read_waiting_room

        with read_waiting_room(self.root):
            view = self.read_list(name)
            selected = review.select_review_rows(view)
            say_so = ingest.say_so_for(self.root, view["path"])
            store = store_module.load_store(self.root)
            wanted = {
                sid for _, record in selected
                for sid in (record.get("supports") or []) + (record.get("derived_from") or [])
            }
            statements = {}
            for sid in sorted(wanted):
                if sid in store.by_id:
                    node = presenter.statement_answer(store, sid, 0)["nodes"][0]
                    statements[sid] = {
                        "status": node["status"], "text": node["text"],
                        "author": node["statement_author"],
                    }
            entries = review.build_review_entries(
                selected, statements, attested_only=attested_only
            )
            inactive = set(view["changes"]["replaced"]) | set(view["changes"]["closed"])
            active = [(line, r) for line, r in view["rows"] if r["label"] not in inactive]
            block_of = lists.block_roots(
                active, view["entered"], lists.detached_labels(view["answers"])
            )
            # A block's formulations stand together, the original first.
            order = {
                record["label"]: at
                for at, record in enumerate(
                    pages.order_with_alternatives([r for _, r in active])
                )
            }
            entries.sort(key=lambda e: (
                order.get(block_of.get(e["label"], e["label"]), 0), order.get(e["label"], 0)
            ))
        if any(entry["belege"] for entry in entries):
            belege_view.attach_contexts(entries, 0, domain=domains.of_store(self.root))
        return {
            "name": name,
            "title": view["title"] or name,
            "entries": entries,
            "viewer": self.viewer,
            "attested_only": attested_only,
            "state": say_so["list_state"],
            "selection": say_so["selection"],
            "alternative_of": {
                label: record["alternative_of"]["label"]
                for label, record in view["by_label"].items()
                if isinstance(record.get("alternative_of"), dict)
            },
            "block_of": block_of,
            "lapsed": say_so["summary"]["mark_lapsed"],
        }

    # --- the one write ------------------------------------------------------

    def append_answer(self, name: str, answer):
        """One answer, or a block's answers as a list, checked whole and appended together."""
        from door.waiting_storage import lock_waiting_room

        if isinstance(answer, list):
            if not answer or len(answer) > 50:
                raise StoreError("a block's answers are one to fifty answers")
            with lock_waiting_room(self.root):
                view = self.read_list(name)
                for item in answer:
                    self.check_open_answer(view, item)
                return lists.append_answers(lists.answers_path(view["path"]), answer, view["by_label"])
        with lock_waiting_room(self.root):
            view = self.read_list(name)
            self.check_open_answer(view, answer)
            return lists.append_answer(lists.answers_path(view["path"]), answer, view["by_label"])

    def check_open_answer(self, view: dict, answer) -> None:
        """An answer names an open draft of this list and no Fassung it does not have."""
        label = answer.get("label") if isinstance(answer, dict) else None
        if not isinstance(label, str):
            raise StoreError("an answer needs a draft label")
        if label in view["entered"]:
            raise StoreError(f"{label} is entered already, as {view['entered'][label]}")
        if label in view["changes"]["replaced"] or label in view["changes"]["closed"]:
            raise StoreError(f"{label} is no longer open; reload the list before answering")
        shown = answer.get("wording")
        latest = waiting_wordings.current(
            view["by_label"].get(label) or {}, view["wordings"].get(label)
        )["wording"]
        if isinstance(shown, int) and not isinstance(shown, bool) and shown > latest:
            raise StoreError(f"{label} has no Fassung {shown}; reload the list before answering")

    def alternative(self, name: str, body) -> dict:
        """Owner's alternative to a draft, from its "+": the door's function, in-process."""
        path = self.list_path(name)
        if not isinstance(body, dict) or not {"of", "based_on", "text"} <= set(body) or (
            set(body) - {"of", "based_on", "text", "text_lang"}
        ):
            raise StoreError("expected: of, based_on, text and optionally text_lang")
        return waiting_alternatives.add_alternative(
            self.root, path.name, body["of"], body["based_on"], body["text"],
            body.get("text_lang"), werkbank_url=self.url,
        )

    def reword(self, name: str, body) -> dict:
        """Owner's new Fassung of one draft, from its list page: the door's waiting reword."""
        path = self.list_path(name)
        if not isinstance(body, dict) or not {"label", "based_on", "text"} <= set(body) or (
            set(body) - {"label", "based_on", "text", "text_lang"}
        ):
            raise StoreError("expected: label, based_on, text and optionally text_lang")
        request = {
            "name": path.name,
            "label": body["label"],
            "based_on": body["based_on"],
            "text": body["text"],
            "by": store_module.owner_token(),
            "where": "werkbank",
        }
        if "text_lang" in body:
            request["text_lang"] = body["text_lang"]
        return waiting_wordings.reword_draft(
            self.root, request, write=True, werkbank_url=self.url
        )


def make_handler(bench: Werkbank, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{host}" for host in allowed_hosts}
    if bench.url is None:
        bench.url = f"http://127.0.0.1:{port}"

    class Handler(BaseHTTPRequestHandler):
        server_version = "Werkbank/1"

        def log_message(self, fmt: str, *args) -> None:
            sys.stderr.write(f"{self.log_date_time_string()} {fmt % args}\n")

        def refuse(self, status: HTTPStatus, message: str, as_json: bool = False) -> None:
            body = (
                pages.json_body({"error": message})
                if as_json
                else pages.page("Werkbank", f'<p class="problems">{pages.esc(message)}</p>').encode()
            )
            self.send(status, body, "application/json" if as_json else "text/html; charset=utf-8")

        def send(self, status: HTTPStatus, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def host_is_ours(self) -> bool:
            return self.headers.get("Host", "") in allowed_hosts

        def do_HEAD(self) -> None:  # noqa: N802 (the http.server name)
            if not self.host_is_ours():
                return self.refuse(HTTPStatus.MISDIRECTED_REQUEST, "only 127.0.0.1")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802 (the http.server name)
            if not self.host_is_ours():
                return self.refuse(HTTPStatus.MISDIRECTED_REQUEST, "only 127.0.0.1")
            started = time.monotonic()
            path = urlsplit(self.path).path
            try:
                if path == "/":
                    rows, others = bench.overview_rows()
                    body = pages.render_overview(rows, others, str(bench.root))
                elif path.startswith("/liste/"):
                    body = pages.render_list(bench.list_view(unquote(path[len("/liste/"):])))
                elif path == "/neu":
                    body = entry_page.render_entry_page(str(bench.root))
                elif path.startswith("/kontrolle/"):
                    query = parse_qs(urlsplit(self.path).query)
                    body = pages.render_review(bench.review_view(
                        unquote(path[len("/kontrolle/"):]),
                        attested_only=query.get("belege", ["attested"])[0] != "alle",
                    ))
                else:
                    return self.refuse(HTTPStatus.NOT_FOUND, f"no page {path}")
            except StoreError as error:
                return self.refuse(HTTPStatus.NOT_FOUND, str(error))
            self.send(HTTPStatus.OK, body.encode("utf-8"), "text/html; charset=utf-8")
            self.log_message("%s made in %.2f s", path, time.monotonic() - started)

        def do_POST(self) -> None:  # noqa: N802
            if not self.host_is_ours():
                return self.refuse(HTTPStatus.MISDIRECTED_REQUEST, "only 127.0.0.1", as_json=True)
            origin = self.headers.get("Origin")
            if origin is not None and origin not in origins:
                return self.refuse(HTTPStatus.FORBIDDEN, "foreign origin", as_json=True)
            if self.headers.get("X-Werkbank") != "1" or not (
                self.headers.get("Content-Type", "").startswith("application/json")
            ):
                return self.refuse(HTTPStatus.FORBIDDEN, "not from the Werkbank's page", as_json=True)
            path = urlsplit(self.path).path
            if path in ("/api/neu/pruefen", "/api/neu/eintragen"):
                return self.post_new(path)
            if path.startswith("/api/alternative/"):
                return self.post_alternative(unquote(path[len("/api/alternative/"):]))
            if path.startswith("/api/fassung/"):
                return self.post_reword(unquote(path[len("/api/fassung/"):]))
            if path.startswith("/api/eintragen/"):
                return self.post_list_entry(unquote(path[len("/api/eintragen/"):]))
            if not path.startswith("/api/antwort/"):
                return self.refuse(HTTPStatus.NOT_FOUND, f"no route {path}", as_json=True)
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self.refuse(HTTPStatus.BAD_REQUEST, "no answer, or too long", as_json=True)
            try:
                answer = json.loads(self.rfile.read(length).decode("utf-8"))
                written = bench.append_answer(unquote(path[len("/api/antwort/"):]), answer)
            except (ValueError, StoreError) as error:
                return self.refuse(HTTPStatus.BAD_REQUEST, str(error), as_json=True)
            self.send(HTTPStatus.OK, pages.json_body(written), "application/json")

        def read_json(self, limit: int):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > limit:
                raise ValueError("no body, or too long")
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def post_reword(self, name: str) -> None:
            """/api/fassung/<name>: Owner's new Fassung, written by the door, or why not."""
            try:
                result = bench.reword(name, self.read_json(MAX_BODY))
            except (ValueError, StoreError) as error:
                return self.refuse(HTTPStatus.BAD_REQUEST, str(error), as_json=True)
            status = {
                "written": HTTPStatus.OK, "unchanged": HTTPStatus.OK,
                "conflict": HTTPStatus.CONFLICT, "refused": HTTPStatus.CONFLICT,
                "missing": HTTPStatus.NOT_FOUND,
            }.get(result["state"], HTTPStatus.BAD_REQUEST)
            self.send(status, pages.json_body(result), "application/json")
            self.log_message(
                "/api/fassung/%s · %s · %s", name, result.get("label"), result["state"]
            )

        def post_alternative(self, name: str) -> None:
            """/api/alternative/<name>: Owner's alternative, added by the door, or why not."""
            try:
                result = bench.alternative(name, self.read_json(MAX_BODY))
            except (ValueError, StoreError) as error:
                return self.refuse(HTTPStatus.BAD_REQUEST, str(error), as_json=True)
            status = {
                "written": HTTPStatus.OK, "conflict": HTTPStatus.CONFLICT,
                "refused": HTTPStatus.CONFLICT, "missing": HTTPStatus.NOT_FOUND,
            }.get(result["state"], HTTPStatus.BAD_REQUEST)
            self.send(status, pages.json_body(result), "application/json")
            self.log_message(
                "/api/alternative/%s · %s → %s · %s", name, result.get("of"),
                result.get("label"), result["state"],
            )

        def post_list_entry(self, name: str) -> None:
            """/api/eintragen/<name>: Owner's click on Eintragen at the Kontrollblick."""
            started = time.monotonic()
            try:
                body = self.read_json(MAX_BODY)
                result = bench.list_entries.enter(bench, name, body, bench.belegwerk)
            except entry.Refused as refused:
                self.log_message("/api/eintragen/%s refused: %s", name, refused.message)
                return self.send(
                    HTTPStatus(refused.status), pages.json_body(refused.body()), "application/json"
                )
            except (ValueError, StoreError) as error:
                return self.refuse(HTTPStatus.BAD_REQUEST, str(error), as_json=True)
            self.send(HTTPStatus.OK, pages.json_body(result), "application/json")
            self.log_message(
                "/api/eintragen/%s · %s · %.2f s", name,
                ", ".join(f"{i['label']} → {i['id']}" for i in result["eingetragen"])
                + (" · zweiter Klick, kein Akt" if result.get("wiederholt") else ""),
                time.monotonic() - started,
            )

        def post_new(self, path: str) -> None:
            """/api/neu/pruefen and /api/neu/eintragen: a record from the viewer."""
            started = time.monotonic()
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_RECORD_BODY:
                return self.refuse(HTTPStatus.BAD_REQUEST, "no record, or too long", as_json=True)
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError as error:
                return self.refuse(HTTPStatus.BAD_REQUEST, f"not JSON: {error}", as_json=True)
            try:
                if path == "/api/neu/pruefen":
                    if not isinstance(body, dict) or set(body) != {"record"}:
                        raise entry.Refused("erwartet: {\"record\": {...}}", status=400)
                    result = entry.check(bench.root, body["record"], bench.belegwerk, bench.viewer)
                    said = (
                        f"{len(result['belege'])} Belege, "
                        f"{sum(b['verified'] for b in result['belege'])} bestätigt, "
                        f"{len(result['similar'])} ähnliche, "
                        + ("gesperrt" if result["blocked"] else "frei")
                    )
                else:
                    result = bench.entries.enter(bench, body, bench.belegwerk)
                    said = f"{result['ziel']} → " + (
                        result.get("liste") or f"{result['id']} ({result['status']})"
                    ) + (" · zweiter Klick, kein Akt" if result.get("wiederholt") else "")
            except entry.Refused as refused:
                self.log_message("%s refused: %s", path, refused.message)
                return self.send(
                    HTTPStatus(refused.status), pages.json_body(refused.body()), "application/json"
                )
            except StoreError as error:
                return self.refuse(HTTPStatus.BAD_REQUEST, str(error), as_json=True)
            self.send(HTTPStatus.OK, pages.json_body(result), "application/json")
            self.log_message("%s · %s · %.2f s", path, said, time.monotonic() - started)

    return Handler


def serve(bench: Werkbank, port: int) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(bench, port))
    sys.stderr.write(
        f"Werkbank on http://127.0.0.1:{port}/ · store {bench.root} · viewer {bench.viewer}\n"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
