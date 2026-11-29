brief version 9 (2026-10-01)

## first

Read this once per session, before the first call. The design is the set of
public level pages under docs/system-description/; where this brief
and they disagree, they win. Every act is on the owner's initiative: an agent never
starts an ingestion, a selection or a ruling, and writes status `proposed`
and nothing else. What an agent notices goes into its report to the owner, not into
the store.

## asking

`ask WORD...` answers from the discussable set (proposed, attested, corrected,
conjectured; `--all` adds parked and rejected). Four ways:

- `ask WORD...` (default): several words are joined by OR — a statement
  matching any of them is a hit; hits carrying more of the words come first,
  each naming the words it carries. Every word stands at a word start, over
  light stems. `--and` requires every word: reading order, near hits (all
  words but one) follow, marked.
- `--mode lexical`: the same word matches, ranked by weight (BM25); any
  word by default, every word with `--and`. The word side of `hybrid`
  follows the same switch.
- `--mode semantic`: by meaning, through the embeddings; no word needs to
  match. A hit here is a hit by meaning: its head line says "meaning N".
- `--mode hybrid`: words and meaning fused; the head line says both ranks.

The store holds German and English statements, and the model ranks by the
language of the question: a German question hides the English statements
and the other way round. So every question by meaning carries both
wordings: `--also "the English phrasing"` beside the German words (or the
other way round), repeatable; a statement stands by its best rank over the
phrasings. Give the other literature's own terms, not a word-for-word
translation.

`--quotes` searches the Beleg quotes too; a hit found only there is marked,
because the source saying it is not the store asserting it. `--depth N`
expands linked statements; every hit names its whole chain (see reading).
`--json` gives the statement object. The ranked
modes refresh the derived index first when the store changed and print the
embedding cost; `index --status` reports without spending.

## reading

`statement show ID`, `derivation ID`, `notes`, `segmentations`. A derived
statement shows its premises instead of a Beleg. Nothing read is an act.
`statement show` takes several ids in one call; an unknown id is reported,
not refused. `waiting list` and `waiting show NOTE` read the waiting room as
written, unverified.

Every link between statements is shown from both sides, each side in its
own words: `abgeleitet aus` on the conclusion and `daraus abgeleitet` on the
premise; `gestützt durch` on the statement borne out and `stützt` on the
statement bearing it out; `widerspricht` and `widersprochen durch`;
`qualifiziert` and `qualifiziert durch`. The store holds each link once, on
the statement that carries it; the other side is computed when read, so
nothing is ever written onto the statement a link names.

Every statement returned, by `ask`, `statement show` or `derivation`, also
names its whole chain under `Kette`: every statement connected to it through
links, however many steps away — `worauf sie ruht` (what it rests on,
transitively: its premises and theirs, the statements bearing it out),
`was auf ihr ruht` (what rests on it), `sonst verbunden` (the rest:
contradictions, qualifications, shared members). In a chain 1 … 10,
statement 3 says that 2 and 1 stand behind it and 4 … 10 ahead. A question
about connections — what supports, contradicts, qualifies or follows from a
statement, what a claim rests on, where a contradiction sits — is answered
from the whole chain, never from the direct neighbours alone: read every id
the chain names (`statement show ID...` takes them all in one call, or
`--depth N` with the number of steps the `Kette` line reports) and take all
of it into account, in the direction its words give. In `--json` every link
carries `phrase`, its reading from this side, and every statement `chain`
(`others`, `reach`, `upstream`, `downstream`, `lateral`; members as id,
status, available).

`chains ID... [--ask WORD...]...` (provisional, 2026-09-26) answers for a
set of seeds at once: the net around them — every statement their chains
name, every link among them with its words from both sides, the islands they
form and whether the groups meet. Seeds are ids, or the hits of a question
(`--ask`, repeatable, one group each). `--json` gives the net as data;
`--html` writes a rebuildable page below the profile's private cache path and prints its path.

## honesty

A question of two or more words always prints how often each word matches
on its own. Read a zero under `--and` against it: it means no statement
carries all the words together, not that none carries any.

Silence asserts nothing: "no statements match" means not found in what was
searched, in the mode and scope named. A Beleg is bytes the Belegwerk
returned through cite; the door verifies it at entry and before serving, and
a typed span is never a Beleg. Quote a statement's wording verbatim, with
its id and status.

## writing

Prepare a list for the waiting room only when the owner says so. Use the door's
waiting interface instead of constructing the final Markdown file:

- `waiting check REQUEST.json --json` checks the list and its Belege.
  `--structure-only` checks format and store references without contacting
  the Belegwerk; it does not verify quotations.
- `waiting submit REQUEST.json --json` previews the handoff; add `--write`
  to publish the complete checked list on the owner's instruction. The result
  includes the list's Werkbank link. An identical retry returns the existing
  list; changed content under the same name is refused, preserving answers.
- `waiting status NAME --json` reports which drafts have answers, which are
  marked to enter and which already entered. It includes each original
  record, the latest human answer and its note, and the statement id after
  entry. Research instructions survive partial entry of a list. `text`
  is the draft's current Fassung, its latest wording, while
  `record` stays the draft as written; `wording` is the Fassung's number,
  `wordings` every Fassung with who wrote it, where and when, and
  `mark_lapsed` says that the owner's mark to enter lapsed after an agent's
  Fassung. `alternative_of` names the draft and Fassung
  an alternative was made from, `alternatives` the alternatives made from a
  draft. The owner makes alternatives himself, at the Werkbank only; a thread never
  makes one. Each is a draft of its own: reword, replace or close it on his
  word like any draft, and name it by its own label. At the
  Werkbank an original and its alternatives form one block with one set of
  Beleg marks: while the original is open, an alternative's `answer` carries
  the original's Beleg marks, similar marks and note beside its own mark to
  enter, and `marks_from` names the original. `detached` true means the owner took
  an alternative out of its block ("loslösen"): it has no marks, its own
  note holds the passages he pasted, and it never enters as it stands. On
  his word, find each pasted passage in the Belegwerk (pasted text is a
  pointer, never a Beleg), verify it with cite, and replace the detached
  alternative with `waiting update` by a draft of its own: his current
  sentence (`text` from status), `proposed: OWNER_TOKEN`, no `alternative_of`,
  exactly the Belege that carry the sentence, and an `assessment` naming
  which pasted passage became which Beleg and what was not found.
- `waiting reword REQUEST.json --json` adds a new
  Fassung of one open draft's sentence, only on the owner's word. Copy the draft's
  `wording` from status into `based_on`; `by` is `agent`, or `OWNER_TOKEN` when the
  sentence is the owner's own words from the chat, verbatim; `where` is `thread`
  and `where_detail` names the thread. Without `--write` it previews; with
  it one Fassung is added and nothing else changes: the label, the Belege
  and the owner's marks stay, except that his mark to enter lapses after your
  Fassung until he marks again at the Werkbank. A newer Fassung refuses the
  request and hands back the current one: read it and discuss before you
  try again. Earlier Fassungen stay; only the latest enters. A statement
  already in the store is never reworded here; its wording changes only
  through korrigieren in a sitting.
- `waiting update REQUEST.json --json` previews additions, replacement
  drafts and explicit closures after discussing them with the owner; `--write`
  applies the update. Copy `current_state` from status into the request's
  `expected_state` (it also counts `wordings`). A newer answer, entry,
  list update or Fassung causes a conflict. For the sentence alone use
  `reword`; update is for any other change, such as Belege, supports or a
  derivation.
  Each replacement gets a new label and starts unanswered; the previous
  draft and its answers stay in the history. Already entered statements
  cannot be changed here; their ids may be used as supports or premises
  in new drafts. Suggested supports are shown as choices at the Werkbank;
  only the ones the owner marks enter with the statement. `waiting update --help`
  describes add, replace and close.

A proposal stands in one place, the waiting room. Until the owner's word
puts it there it exists only in the chat. In a Beleg viewer note or a
statement chain, name a draft by its list and label, or a stored
statement by its id; never copy a proposed sentence there. Your own
commentary in a note stays yours and is no proposal. A note or chain that
still copies proposed sentences is moved over one at a time, on the owner's word:
its sentences go into the waiting room as a list, then the note or chain is
rewritten to name them.

A returned Werkbank address is a handoff link, not confirmation that the
service is currently running. The Werkbank's open view omits entered,
replaced and explicitly closed drafts; they remain accessible in its history.

The request is one JSON object with `name`, `title`, optional `context`, and
`records`. Each record uses the ingestion format (`ingest --help`) and also
carries `label`, `proposed`, `assessment` and `similar` (system/door/lists.py).
`waiting submit --help` shows the complete request form; `-` reads standard
input. Preserve the research origin on each record. The door produces one
compatible note with one JSON Lines block. Existing notes remain readable.
With a different `--store`, pass `--werkbank-url` for the service serving it.

Submitting or updating a list creates no statements or rulings. The owner shapes it at the
Werkbank; its marks save a pending selection, not permission to ingest it.
The owner enters the selection himself: his click on `Eintragen`
on the Werkbank's Kontrollblick enters what that page shows, as his, through
the door. After his review a thread does not run the entry unless he asks it
to, and an agent never clicks `Eintragen` for him. If he asks a thread,
entry is a separate step after the owner explicitly asks to enter the marked statements,
possibly after discussing the selection with an agent. Saying that the review is
finished (for example "fertig" or "gemacht") is not that instruction. Only then
does `ingest --answers --by OWNER_TOKEN` enter what he marked, as his, after a dry run:
the dry run prints the list's state, and `--write` needs it as
`--expected-state`, so a list changed in between refuses the write.
A contextual confirmation is sufficient when entering that concrete selection is
explicitly under discussion; no fixed phrase is required. Approval of the UI or
of a list revision is not permission to ingest. Before writing, compare the
current selection and the dry-run records with what the owner approved; changed content
goes back to discussion. After writing, read back and report what actually entered.
Each marked draft enters in its latest Fassung, whoever wrote it; a
draft whose mark to enter lapsed stays out and is named in the dry run.

The Werkbank's `Kontrollblick` is a view of the selected drafts and
evidence in their full wording, without surrounding source text or list comments.
Its default filter shows only already attested statement supports; excluded
selected supports remain selected and are explicitly counted. That display filter
does not change ingestion. Use the complete selection when discussing an entry.
Its one button, `Eintragen`, stands on the view of the complete
selection; it is the owner's, and a click refused because the list changed writes
nothing.
What else a thread finds stays in its report. Statuses beyond `proposed`
come only from the owner's marks, from sittings through `apply`, or from his own
entry. Notes stay on their statement.

`ingest --by OWNER_TOKEN --status proposed` enters the owner's own statement proposed, under
his hand and without a ruling, for his later ruling; it is refused with
`--by agent`. At the Werkbank's `/neu` page the owner enters a statement he
composed in the Beleg viewer by his own click, into the waiting room,
attested or proposed; an agent never clicks there for him.

## calling

`OWNER_TOKEN` in this brief means the profile's `person.owner_token`: `owner`
for a new store, or the compatible legacy token `mz` for an existing store.
Substitute the actual token before calling a command.


`aussagewerk --help` lists every command; `aussagewerk COMMAND --help` its
arguments. The store comes from `--store`, then `$AUSSAGEWERK_STORE`, then
`paths.aussagewerk_store` in `<data>/profile.toml` (default `<data>/aussagewerk`).
The data folder is `$BELEGWERK_DATA`, otherwise `~/Belegwerk-Daten`.
Application checkouts never supply a fallback store or credentials.
