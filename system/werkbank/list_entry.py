"""Owner's click on Eintragen on the Kontrollblick: Ingest from a list, in-process.

The seam (L6, "Owner at the Werkbank, entry from a list"): the Kontrollblick in
its view of the whole selection carries one button.  The page carries the
state it showed and posts it:

  POST /api/eintragen/<name>
      {"stand":   {"revision": …, "answers": …, "entered": …, "wordings": …},
       "auswahl": [{"label": "M23", "wording": 2}, …],
       "sitzung": "<the page's session token>"}

The door's own function (ingest.enter_list) does the rest under the waiting
room's lock: it compares state and selection with what the page showed, and
any difference refuses with nothing written; otherwise the dry run, every
Beleg re-verified, then the write given the dry run's plan, one act, one
commit, the backup after it.  The answer names every entered statement, read
back through the door's read, and the commit.  A second click with the same
session token returns the first result and performs no act.

L5: the Werkbank hands the selection to the door on Owner's click; his click is
his instruction to enter.  It owns nothing in the store.
"""

from __future__ import annotations

import threading

from door import ingest, lists
from door.store import StoreError

from . import entry

STATE_KEYS = ("revision", "answers", "entered", "wordings")
MEMO_SIZE = 200

STATE_WORDS = {
    "revision": "Die Liste wurde überarbeitet (Revision {was} → {now})",
    "answers": "Neue Bearbeitungen an der Liste (Vormerkungen, Belegauswahl oder Notizen: {was} → {now} Zeilen)",
    "entered": "Inzwischen eingetragen: Einträge {was} → {now}",
    "wordings": "Neue Fassungen in der Liste: {was} → {now}",
}


def check_body(body) -> tuple[dict, dict, str]:
    """The request's shape: the state and selection the page showed, and its session."""
    if not isinstance(body, dict) or set(body) != {"stand", "auswahl", "sitzung"}:
        raise entry.Refused("erwartet: {\"stand\": …, \"auswahl\": […], \"sitzung\": …}", status=400)
    stand, auswahl, sitzung = body["stand"], body["auswahl"], body["sitzung"]
    if (
        not isinstance(stand, dict)
        or set(stand) != set(STATE_KEYS)
        or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in stand.values())
    ):
        raise entry.Refused("Der Stand der Seite fehlt oder ist unvollständig.", status=400)
    if not isinstance(auswahl, list) or not auswahl:
        raise entry.Refused("Die Seite hat keine Auswahl geschickt.", status=400)
    selection = {}
    for item in auswahl:
        if (
            not isinstance(item, dict)
            or set(item) != {"label", "wording"}
            or not isinstance(item["label"], str)
            or not lists.LABEL.fullmatch(item["label"])
            or not isinstance(item["wording"], int)
            or isinstance(item["wording"], bool)
            or item["wording"] < 1
            or item["label"] in selection
        ):
            raise entry.Refused("Die Auswahl der Seite ist nicht lesbar.", status=400)
        selection[item["label"]] = item["wording"]
    if not isinstance(sitzung, str) or not entry.SESSION.match(sitzung):
        raise entry.Refused("Die Seite hat keine gültige Sitzungskennung geschickt.", status=400)
    return stand, selection, sitzung


def change_words(changes: dict) -> list[str]:
    """What changed since the page was shown, in Owner's words."""
    out = [STATE_WORDS[d["key"]].format(**d) for d in changes.get("state") or []]
    selection = changes.get("selection") or {}
    out += [f"Neue Fassung bei {label}" for label in selection.get("reworded") or []]
    out += [f"Neu zur Übernahme vorgemerkt: {label}" for label in selection.get("added") or []]
    out += [f"Nicht mehr zur Übernahme vorgemerkt oder schon eingetragen: {label}"
            for label in selection.get("removed") or []]
    return out


class ListEntries:
    """The guard: one act per list and page session, acts one at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.memo: dict = {}

    def enter(self, bench, name: str, body, door_factory) -> dict:
        stand, selection, sitzung = check_body(body)
        key = (sitzung, name)
        with self.lock:
            first = self.memo.get(key)
            if first is not None:
                # The list may have moved to the harvested folder with this act.
                return dict(first, wiederholt=True)
            path = bench.list_path(name)
            try:
                result = ingest.enter_list(
                    bench.root, path, expected_state=stand, expected_selection=selection,
                    doors=lambda: entry.make_door(door_factory),
                )
            except StoreError as error:
                raise entry.Refused(f"Die Tür hat abgelehnt: {error}") from error
            if result["state"] == "changed":
                raise entry.Refused(
                    "Seit die Seite angezeigt wurde, hat sich die Liste geändert; nichts "
                    "eingetragen. Lade den Kontrollblick neu und prüfe noch einmal.",
                    change_words(result["changes"]), status=409,
                )
            if result["state"] == "changed_plan":
                raise entry.Refused(
                    "Zwischen Probelauf und Eintrag hat sich geändert, was die Tür eintragen "
                    "würde; nichts eingetragen. Lade den Kontrollblick neu.",
                    status=409,
                )
            if result["state"] == "nothing":
                raise entry.Refused(
                    "Nichts einzutragen: " + "; ".join(result["problems"]), status=409
                )
            if result["state"] != "entered":
                raise entry.Refused("Die Tür nimmt die Auswahl nicht an; nichts eingetragen.",
                                    result["problems"])
            done = {
                "ok": True,
                "zustand": "eingetragen",
                "liste": path.name,
                "eingetragen": [
                    dict(item, statement=entry.read_back(bench.root, item["id"]))
                    for item in result["entered"]
                ],
                "commit": (result.get("commit") or {}).get("commit_hash"),
                "liste_verschoben": (result.get("finished") or {}).get("list_moved"),
                "offen": (result.get("finished") or {}).get("waiting"),
            }
            if len(self.memo) >= MEMO_SIZE:
                self.memo.pop(next(iter(self.memo)))
            self.memo[key] = done
            return dict(done, wiederholt=False)
