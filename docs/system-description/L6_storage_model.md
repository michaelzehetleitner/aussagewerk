# L6 — Where things live

The application checkout contains code and public documentation. Private
configuration and data live outside it. The data folder is `$BELEGWERK_DATA`,
or `~/Belegwerk-Daten`. The profile is `<data>/profile.toml`; relative profile
paths resolve under the data folder. Store precedence is `--store`, then
`$AUSSAGEWERK_STORE`, then `paths.aussagewerk_store` (default `aussagewerk`
under data). No missing profile falls back to checkout data.

| Information | Location and authority |
|---|---|
| Statements, evidence, terms, rulings, sittings, negative findings and segmentation drafts | Dolt database below `<store>/db`; every named act is one commit. |
| Record shapes and vocabularies | `<store>/schema.json`, copied from the selected domain template when an empty store is created. |
| Owner and co-authors | `<store>/persons.json`; person tokens identify authors and commit identity. A compatible legacy store can retain `mz` as its owner token. |
| Waiting lists | `<store>/waiting`; one Markdown note with one JSON Lines draft block, plus append-only answer and Fassung files. |
| Entered list history | `<store>/harvested`; entered labels and statement ids remain traceable to their lists and wordings. |
| Derived word/meaning index | `<store>/index.sqlite`; rebuildable from records, with vectors cached by wording hash. |
| Rebuildable HTML pages | `<data>/cache/aussagewerk` unless the profile selects another private cache. |
| Optional API credentials | Environment, or `<data>/credentials/openai.env`; application checkout files are never credential sources. |
| Backups | SQL dump and its Git commit in the private store repository; an optional Dolt `backup` remote selected explicitly by the owner. |

New stores are created only at an absent or empty destination. Their domain
is fixed at creation. Research and legal stores use one implementation;
legal vocabularies narrow supported record kinds and links. Existing stores
retain their checks and owner-token compatibility; copying application code
migrates no data.

The door accepts JSON Lines ingestion and structured waiting-room requests.
Lists carry labels, assessments, source references and similar statements.
A Fassung appends `{label, wording, text, text_lang, by, where, where_detail,
at}`; numbering is per draft and the newest wording counts. Lists retain
original drafts and revisions; marks and wordings are independently recorded.
The shared lock and expected-state guards prevent stale publication or entry.

Werkbank runs on loopback using the profile's port. Pages are computed from
door reads. Its full Kontrollblick shows exactly the selected current
statements and evidence and passes an expected state back to entry. A second
successful click with the same session returns the prior result without a
new act. A viewer-to-Werkbank composed statement travels in a URL fragment;
the receiver verifies its evidence before offering entry.

Rulings are append-only authority. Current status, corrected wording and
rubric fields can be checked against ruling history. Search indexes, chain
views and display pages are derived; earlier authored values are read from
history rather than reconstructed. Segmentation version 1 stores partial
analyses and exact span witnesses with independent draft state. Later
approval or richer relation vocabularies remain outside this implementation.

Backups contain private documents, statements and identities. Configure
backup destinations deliberately; a public source-code repository is never
an appropriate backup remote for a user's statement store.
