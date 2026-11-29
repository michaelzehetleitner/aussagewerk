# L4 — How the store changes

Every act has a human trigger, named input, guards and effects. Agents never
start ingestion, selection, ruling or note handling on their own. Reads are
not acts. All changes go through the door.

| Act | Trigger and effect |
|---|---|
| Ingest | On human instruction, exact statements and verified evidence enter. Agent entries are proposed; human entries may be attested or explicitly proposed. |
| Ingest from a list | The owner's Eintragen click on the full Kontrollblick, or a separately authorized agent entry, enters selected drafts in their latest wording with selected evidence. Marks alone authorize no entry. |
| Reword a waiting draft | Human wording, or an agent wording on instruction, appends a Fassung. An outdated base refuses the update. Agent wording lapses the draft's entry mark until reviewed again. Evidence marks stay. |
| Alternative / detach | Only the owner's Werkbank interaction creates or detaches an alternative. Evidence marks belong to the block; each formulation's entry mark remains its own. Detached drafts cannot enter. |
| Complete origin | Append missing research context to proposed records, preserving prior origin and all other fields. |
| Attach / detach evidence | On instruction, verified evidence is added or removed. The last evidence remains unless explicitly allowed to leave. |
| Select | A human description determines a set, blind or visible. A skipped record returns with broader context. |
| Rule | One human ruling per statement per sitting, plus any note. Earlier rulings are never overwritten. |
| Apply | After a dry run, apply the whole sitting once. Rulings determine status, corrected wording, reasons and notes; partial or repeated application is refused. |
| Attest at the door | A human's direct ruling turns one proposed statement into attested and writes its ruling row in the same transaction. |
| Change a record note | Replace current working text without changing the ruling note, wording or status. Earlier values remain in history. |
| Negative finding | Record an instructed unsuccessful search and its scope without changing statement status. |
| Segmentation draft / rebase | Validate exact spans and complete payload shape. Keep approval at draft; rebase stale wording explicitly rather than carrying old spans. |

A list's publication, answers, Fassungen and entry share a lock. Entry
re-verifies every selected Beleg. A change between preview and write refuses
entry; one failed evidence check refuses the whole act. Only the latest
Fassung enters, and earlier forms remain with the waiting/harvested list.

An agent never clicks a human entry button. A finished review or approved
interface is no instruction to ingest. A separately authorized agent entry
must compare the current selection with the approved selection, then read
back and report what entered.

No agent status beyond proposed, deletion by ruling, second ruling in the
same sitting, double/partial apply, fabricated evidence, or unchecked stale
write is allowed. Merge rubrics, term attestation and further decomposition
acts remain open until explicitly designed.
