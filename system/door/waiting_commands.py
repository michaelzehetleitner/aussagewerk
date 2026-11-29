"""CLI adapter for preparing research lists for the Werkbank.

The application operations live in waiting_submission. This adapter reads
one JSON request, selects the operation and prints its structured result.
It neither writes Markdown nor implements evidence or publication rules.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .store import StoreError

REQUEST_HELP = """\
One JSON object, from a file or '-' for standard input:

  {
    "name": "research-topic",
    "title": "Research topic",
    "context": "Research question and context for this list (optional).",
    "records": [
      {
        "label": "draft-1",
        "text": "The statement to examine, verbatim.",
        "proposed": "agent_text",
        "assessment": "Why the source supports it, and what remains open.",
        "similar": [],
        "belege": [],
        "origin": "Research question and source task."
      }
    ]
  }

records use the existing ingestion format (ingest --help). Every record
also requires label, proposed, assessment and similar (door/lists.py).
Labels are unique within the list. proposed is one of OWNER_TOKEN (the profile's
person.owner_token), OWNER_TOKEN_question,
agent_text, agent_je_desto or agent_interpretation; it describes the draft's
origin, not an approval. The example has no Belege: that is reported as
missing evidence, never as verified support. Copy passage quotations and
table selectors from the Belegwerk without rewriting them.

check validates records, references and every supplied Beleg. Use
--structure-only for an offline format/reference check; this does not
verify quotations. submit checks again and previews the handoff. Only
submit --write publishes the whole list, and only on Owner's instruction.
It creates no statement or ruling. An identical retry returns the existing
list; changed content under the same name is refused. Use update to add
drafts, replace an open draft with a new labelled version, or close one.
Original drafts and Werkbank answers remain in the list's history.

The Werkbank URL is the configured address, not a check that its service
is running. With a different --store, use the URL of the Werkbank serving
that store. --json returns the same result as machine-readable JSON;
exit code 0 means success, 1 a refused request or unavailable dependency.
"""

UPDATE_HELP = """\
Update one list after discussing the changes with Owner. Read waiting status
NAME --json first and copy its current_state into expected_state:

  {
    "name": "research-topic",
    "expected_state": {"revision": 0, "answers": 4, "entered": 10, "wordings": 0},
    "add": [],
    "replace": [{"label": "draft-2", "record": {"label": "draft-2-revised", "...": "..."}}],
    "close": [{"label": "draft-3", "reason": "Closed on Owner's instruction."}]
  }

add and each replacement record use the full waiting-list record format
(waiting submit --help). Every added or revised record needs a new unique
label. Original drafts and answers stay in history; a replacement starts
unanswered. Already entered statements cannot be rewritten here; refer to
their statement_id in supports or derived_from when preparing new drafts.
Proposed supports appear as choices at the Werkbank and only enter when Owner
selects them; their presence in a draft is not an approval.
Research instructions are available in each draft's answer.note in status.
At least one operation is required. A changed expected_state refuses the
whole update, a newer Fassung included; re-read the current status before
deciding how to proceed. For a draft's sentence alone use waiting reword;
update is for any other change, such as Belege, supports or a derivation.

Without --write, this verifies new Belege and previews the changes. With
--write, it publishes the update atomically on Owner's instruction. It creates
no statements or rulings and never rewrites the answers file. Reading and
updating a list do not apply Owner's marks; ingest --answers remains separate.
"""


def reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def reject_nonfinite_number(value: str):
    raise ValueError(f"{value} is not a JSON number")


def read_waiting_request(source: str):
    text = (
        sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    )
    return json.loads(
        text,
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite_number,
    )


def print_waiting_result(result: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print(
            f"waiting · {result.get('state', 'unknown')} · {result.get('name') or ''}"
        )
        for problem in result.get("problems", []):
            print(f"  problem: {problem}")
        for warning in result.get("warnings", []):
            print(f"  warning: {warning}")
        if result.get("werkbank_url"):
            print(f"  Werkbank: {result['werkbank_url']}")
        for key, words in (("current", "current Fassung"), ("wording", "new Fassung")):
            fassung = result.get(key)
            if fassung and not (key == "wording" and fassung == result.get("current")):
                print(
                    f"  {words} {fassung['wording']} ({fassung['by']}"
                    + (f", {fassung['where']}" if fassung.get("where") else "")
                    + f"): {fassung['text']}"
                )
        verification = result.get("verification")
        if verification:
            print(
                f"  Belege: {verification['state']} · "
                f"{verification['verified']}/{verification['supplied']} verified"
            )
        for draft in result.get("drafts", []):
            details = draft.get("state") or ""
            if draft.get("statement_id"):
                details += f" · entered as {draft['statement_id']}"
            print(f"  {draft.get('label', '?')}: {details}")
            for problem in draft.get("problems", []):
                print(f"    problem: {problem}")
            for warning in draft.get("warnings", []):
                print(f"    warning: {warning}")
        if result.get("dry_run") and result.get("ok") and not result.get("existing"):
            print(
                "  Dry run. Add --write to write these changes on Owner's instruction."
            )
    return 0 if result.get("ok") else 1


def run_waiting_request(args) -> int:
    from . import waiting_submission

    try:
        if args.waiting_form == "status":
            result = waiting_submission.read_waiting_status(
                args.store, args.note, werkbank_url=args.werkbank_url
            )
        elif args.waiting_form == "reword":
            from .waiting_wordings import reword_draft

            result = reword_draft(
                args.store,
                read_waiting_request(args.file),
                write=args.write,
                werkbank_url=args.werkbank_url,
            )
        else:
            payload = read_waiting_request(args.file)
            if args.waiting_form == "check":
                result = waiting_submission.check_waiting_list(
                    args.store,
                    payload,
                    verify_belege=not args.structure_only,
                    werkbank_url=args.werkbank_url,
                )
            elif args.waiting_form == "update":
                from .waiting_revision import revise_waiting_list

                result = revise_waiting_list(
                    args.store,
                    payload,
                    write=args.write,
                    werkbank_url=args.werkbank_url,
                )
            else:
                result = waiting_submission.publish_waiting_list(
                    args.store,
                    payload,
                    write=args.write,
                    werkbank_url=args.werkbank_url,
                )
    except (StoreError, OSError, UnicodeError, ValueError) as error:
        result = {
            "ok": False,
            "name": None,
            "state": "error",
            "problems": [str(error)],
            "warnings": [],
        }
    return print_waiting_result(result, args.json)


def register_waiting_commands(forms) -> None:
    from .waiting_submission import default_werkbank_url

    for name, help_text in (
        ("check", "check a research list for the Werkbank, without writing"),
        ("submit", "prepare a list; --write publishes it in the waiting room"),
        ("update", "add, replace or close drafts in an existing list after discussion"),
        ("status", "the list's review and entry progress, as structured data"),
        ("reword", "add a new Fassung of one open draft's sentence, on Owner's word"),
    ):
        from .waiting_wordings import REWORD_HELP

        parser = forms.add_parser(
            name,
            help=help_text,
            description={"update": UPDATE_HELP, "reword": REWORD_HELP}.get(name, REQUEST_HELP),
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        if name == "status":
            parser.add_argument("note", help="the list's name, with or without .md")
        else:
            parser.add_argument(
                "file", help="JSON request file, or '-' for standard input"
            )
        if name == "check":
            parser.add_argument(
                "--structure-only",
                action="store_true",
                help="check format and store references; do not contact the Belegwerk",
            )
        if name in ("submit", "update", "reword"):
            parser.add_argument(
                "--write",
                action="store_true",
                help="write on Owner's instruction; otherwise dry run",
            )
        parser.add_argument(
            "--werkbank-url",
            default=default_werkbank_url(),
            help="address of the Werkbank serving this store, used for handoff links",
        )
        parser.add_argument("--json", action="store_true", help="the result as JSON")
        parser.set_defaults(handler=run_waiting_request)
