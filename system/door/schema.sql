-- The store's database (L6): one Dolt database inside the store's folder.
--
-- Every table below is one row of L6's "Where every fact lives" table, named
-- in the comment above it.  Nothing here decides meaning (L2), no act (L4),
-- no owner (L5).  Dolt speaks MySQL; this file is applied by the door
-- (system/door/import_files.py) and by nothing else.
--
-- Two shape decisions, stated once for all tables:
--
-- Timestamps are VARCHAR, not DATETIME.  Every timestamp in this store is a
-- string Owner's annotator or the Belegwerk wrote (ISO 8601, UTC, microseconds,
-- trailing Z).  Rule 6 keeps source wording verbatim, and an ISO-8601 UTC
-- string sorts and compares exactly like the instant it names, so nothing is
-- lost by not parsing it.  A DATETIME(6) column would drop the Z and re-render
-- the value on every read.
--
-- legacy_json holds every field of a phase-1 record that has no column here,
-- verbatim, so the import loses nothing it did not understand.  It is a
-- holding pen, not a design: a field that turns out to matter earns a column,
-- and that is a development act with its own commit.

-- L6: "a statement as entered: sentence, Belege, who entered it, from which
-- ingestion, when | the statements table, with a Belege table beside it | authority"
CREATE TABLE `statements` (
  `id`                VARCHAR(64)  NOT NULL,
  `text`              TEXT         NOT NULL,
  `text_lang`         VARCHAR(8),
  `kind`              VARCHAR(32),
  `composition`       VARCHAR(16),
  `status`            VARCHAR(16)  NOT NULL,
  `confidence`        VARCHAR(16),
  `confidence_basis`  TEXT,
  `relevance`         VARCHAR(16),
  `repair`            VARCHAR(16),
  `origin`            TEXT,
  `frage`             TEXT,
  `no_support_found`  BOOLEAN,
  -- 255 and not 64: the longest merge proposal in the phase-1 files names its
  -- target as prose, 98 characters of it ("belegmatrix:C06 (evidence/…)"). A
  -- proposal is a proposal; the column records what was proposed.
  `merge_target_id`   VARCHAR(255),
  `merge_target_text` TEXT,
  `text_original`     TEXT,
  `status_note`       TEXT,
  `agent_note`        TEXT,
  -- The reason a ruling gives, free text .  It belongs to
  -- `verwerfen`, the rejection that asserts no error — superseded by a better
  -- statement, a mere example, not wanted — where there is no repair to name
  -- and the reason is the whole content of the verdict; any other response may
  -- carry one too.  Open, so no check: a reason is not a vocabulary.
  `grund`             TEXT,
  -- Who wrote the sentence as it stands: Owner or the model.  Another axis than
  -- entered_by (who stood at the door): Owner's own sentences can enter by an
  -- agent; korrigieren in a sitting makes the author Owner .
  -- `owner` here and below stands for the owner token: a new store gets its owner's
  -- (person.owner_token in the profile, door/import_files.py schema_sql).
  `statement_author`  VARCHAR(16),
  -- How a DERIVED statement follows from the statements it names, in Owner's own
  -- words .  Free text, one or two sentences, stored verbatim;
  -- the premises themselves are rows in `statement_links`, not prose here.
  `derivation`        TEXT,
  `entered_by`        VARCHAR(16),
  `entered_at`        VARCHAR(40),
  `home_file`         VARCHAR(255),
  `legacy_json`       JSON,
  PRIMARY KEY (`id`),
  -- schema.json's kind vocabulary, closed (the public system-description pages: schema.json is the only
  -- schema authority; these six are its values as of 2026-09-01).  Nullable:
  -- the door writes kind only when the ingestion gave one.
  CONSTRAINT `statements_kind_vocab` CHECK (
    `kind` IS NULL OR `kind` IN
      ('definition', 'classification', 'causal', 'probabilistic', 'condition', 'item')
  ),
  CONSTRAINT `statements_composition_vocab` CHECK (
    `composition` IS NULL OR `composition` IN ('atomic', 'compound')
  ),
  -- L3 statement 5, four answers about any statement; `conjectured` is the
  -- status for one Owner holds himself (L3, closed 2026-09-01).
  CONSTRAINT `statements_status_vocab` CHECK (
    `status` IN
      ('proposed', 'attested', 'corrected', 'rejected', 'parked', 'conjectured')
  ),
  -- Who put the sentence into the store.  `extraction` is every record that
  -- came over in the 2026-08-31 extraction from an earlier store, whoever
  -- originally typed it; `agent` and `owner` are what the door's own Ingest
  -- writes from here on.  The finer provenance stays in `origin`, verbatim.
  CONSTRAINT `statements_entered_by_vocab` CHECK (
    `entered_by` IS NULL OR `entered_by` IN ('agent', 'owner', 'extraction')
  ),
  CONSTRAINT `statements_statement_author_vocab` CHECK (
    `statement_author` IS NULL OR `statement_author` IN ('owner', 'llm', 'owner+llm')
  )
);

CREATE INDEX `statements_status` ON `statements` (`status`);
CREATE INDEX `statements_home_file` ON `statements` (`home_file`);

-- L6: the Belege table beside the statements table, same row: "a statement as
-- entered: sentence, Belege, who entered it, from which ingestion, when".
-- Three Beleg families live here.  The harvest era carries its own Belegwerk
-- locator (doc_id, offsets, quote); the table Beleg carries a table selector
-- instead (doc_id, table index, row and column header, the cell's value), the
-- form L2 asks for — "a table value is referenced by table selector plus
-- witness image, never by flattened row text"; the extraction era carries a
-- file and an anchor instead and is L6 debt, to be re-anchored through cite.
-- A quote a Beleg does not hold is never invented (L3 statement 3).
CREATE TABLE `belege` (
  `statement_id`   VARCHAR(64) NOT NULL,
  `position`       INT         NOT NULL,
  `doc_id`         VARCHAR(64),
  `text_start`     BIGINT,
  `text_end`       BIGINT,
  `quote`          TEXT,
  -- The table Beleg's four: the index tables() enumerates the table under, the
  -- row and column header the cell was asked for by, and the value table()
  -- returned.  NULL on a passage Beleg; a Beleg is one shape or the other and
  -- the door refuses one that mixes them.
  `table_index`    INT,
  `row_header`     TEXT,
  `column_header`  TEXT,
  `cell_value`     TEXT,
  `printed_pages`  JSON,
  `work`           TEXT,
  `source`         TEXT,
  `evidence_id`    VARCHAR(64),
  -- 255 and not 64: an extraction-era anchor is sometimes a sentence naming a
  -- table in a research note, the longest 193 characters.  L6 debt: these
  -- leave with the re-anchoring.
  `evidence_anchor` VARCHAR(255),
  -- The Belegwerk's re-verification, written by Ingest and Select, never by a
  -- caller.  NULL means: not re-verified through cite since the store moved
  -- here.  A self-reported flag is not enough anywhere in this loop.
  `verified_ts`    VARCHAR(40),
  `verified_trace` VARCHAR(64),
  `pdf_sha256`     VARCHAR(64),
  `route`          VARCHAR(16),
  `badges`         JSON,
  `legacy_json`    JSON,
  PRIMARY KEY (`statement_id`, `position`),
  CONSTRAINT `belege_statement` FOREIGN KEY (`statement_id`)
    REFERENCES `statements` (`id`) ON DELETE CASCADE
);

CREATE INDEX `belege_doc` ON `belege` (`doc_id`);

-- L6: "a statement as entered" — the links a statement carries on itself.
-- schema.json's `statement_links`: how THIS statement relates to another one,
-- out of the closed vocabulary `statement_link_type`.  Pure information: no
-- defeat, no propagation, nothing executes on a link (schema.json).  The row
-- belongs to the statement being written and points outwards, so writing one
-- never touches the record it points at (L4 Never: no record written outside a
-- named act).
--
-- `derived_from` is the type Owner added on 2026-09-10: a derived statement is a
-- sentence he formulates that follows from statements already in the store,
-- carrying no Beleg of its own, and these links ARE its evidence.  `position`
-- keeps the order the ingestion gave, because a derivation reads in an order.
--
-- No FK on `target_id`: as with the term links, a target that is not in this
-- store is a fact about the store, reported by the reads rather than refused
-- here; the door's own guards refuse an unknown target at entry.
CREATE TABLE `statement_links` (
  `statement_id` VARCHAR(64) NOT NULL,
  `position`     INT         NOT NULL,
  `type`         VARCHAR(32) NOT NULL,
  `target_id`    VARCHAR(64) NOT NULL,
  PRIMARY KEY (`statement_id`, `position`),
  CONSTRAINT `statement_links_statement` FOREIGN KEY (`statement_id`)
    REFERENCES `statements` (`id`) ON DELETE CASCADE,
  CONSTRAINT `statement_links_type_vocab` CHECK (
    `type` IN ('supports', 'qualifies', 'contradicts', 'derived_from')
  )
);

CREATE INDEX `statement_links_target` ON `statement_links` (`target_id`);

-- Draft segmentations are a small, independent aspect of a statement.  The
-- payload stays JSON for the trial, but the door validates it against the
-- named schema version before every write.  Only `draft` is writable today;
-- the other approval states reserve the agreed ladder without implementing
-- promotion.  A draft is mutable through the door, and Dolt keeps each prior
-- form in table history.
CREATE TABLE `segmentations` (
  `id`                  VARCHAR(64) NOT NULL,
  `statement_id`        VARCHAR(64) NOT NULL,
  `approval_state`      VARCHAR(16) NOT NULL,
  `schema_version`      INT         NOT NULL,
  `payload`             JSON        NOT NULL,
  `statement_text_hash` CHAR(64)    NOT NULL,
  `created_by`          VARCHAR(16) NOT NULL,
  `created_at`          VARCHAR(40) NOT NULL,
  `updated_by`          VARCHAR(16) NOT NULL,
  `updated_at`          VARCHAR(40) NOT NULL,
  `origin`              TEXT,
  PRIMARY KEY (`id`),
  CONSTRAINT `segmentations_statement` FOREIGN KEY (`statement_id`)
    REFERENCES `statements` (`id`),
  CONSTRAINT `segmentations_approval_state_vocab` CHECK (
    `approval_state` IN ('draft', 'proposed', 'attested')
  ),
  CONSTRAINT `segmentations_schema_version_positive` CHECK (`schema_version` > 0),
  CONSTRAINT `segmentations_created_by_vocab` CHECK (
    `created_by` IN ('agent', 'owner')
  ),
  CONSTRAINT `segmentations_updated_by_vocab` CHECK (
    `updated_by` IN ('agent', 'owner')
  )
);

CREATE INDEX `segmentations_statement_schema`
  ON `segmentations` (`statement_id`, `schema_version`);

-- L6: "Owner's rulings, with his notes | the rulings table, append-only, filled
-- by Apply from the sitting's rulings file, which is kept as the hand-over"
-- No FK to statements on purpose: an act is recorded as given and never lost
-- (L3 statement 4), so a ruling whose statement is not in this store is kept
-- and reported (notes.py shows it as NOT FOUND), never refused.
CREATE TABLE `rulings` (
  `sitting`            VARCHAR(64) NOT NULL,
  `position`           INT         NOT NULL,
  `statement_id`       VARCHAR(64) NOT NULL,
  `response`           VARCHAR(16) NOT NULL,
  `note`               TEXT,
  -- The reason this ruling gives, free text .  `note` is Owner's
  -- note, which travels with the ruling and is about anything; `grund` is why
  -- the verdict fell as it did.  A `verwerfen` without one is refused at the
  -- door: a rejection that asserts no error is nothing but its reason.
  `grund`              TEXT,
  `corrected_text`     TEXT,
  `relevance_override` VARCHAR(16),
  `ts`                 VARCHAR(40),
  -- when Apply carried this ruling onto the record; NULL while the sitting is
  -- still open or not yet applied
  `applied_at`         VARCHAR(40),
  -- One ruling per id, per sitting (L4 rule 4; the annotator's HTTP 409).  A
  -- skip returns the record to the pool, so the same id is ruled again in a
  -- LATER sitting — a different row, never an overwrite.
  PRIMARY KEY (`sitting`, `statement_id`),
  -- schema.json's ruling_map, closed: the six responses of the earlier rubric
  -- and `verwerfen`, the rejection that names no repair .
  CONSTRAINT `rulings_response_vocab` CHECK (
    `response` IN
      ('ja', 'korrigieren', 'fehler_a', 'fehler_b', 'verwerfen', 'park', 'skip')
  )
);

CREATE INDEX `rulings_statement` ON `rulings` (`statement_id`);

-- L6, the hand-over half of the rulings row: "the sitting's rulings file,
-- which is kept as the hand-over".  One row per sitting, naming the file the
-- rulings came out of and when they reached the records.
-- `task_file` and `served` are Select's half: the set it wrote and how many
-- records it put in front of Owner.  A sitting is still open while `served` is
-- more than the rulings it has, and that derivation must hold in a store whose
-- phase-1 task files are gone.
CREATE TABLE `sittings` (
  `name`         VARCHAR(64) NOT NULL,
  `rulings_file` VARCHAR(255),
  `task_file`    VARCHAR(255),
  `kind`         VARCHAR(32),
  `served`       INT,
  `imported_at`  VARCHAR(40),
  `applied_at`   VARCHAR(40),
  PRIMARY KEY (`name`)
);

-- L6: "terms | the terms table, one row per term, with status proposed or
-- attested | authority".  L6 debt: the term index has no status field yet, so
-- status is NULL until Owner rules one.
CREATE TABLE `terms` (
  `id`               VARCHAR(64) NOT NULL,
  `label`            TEXT,
  `label_alt`        TEXT,
  `definition_beleg` JSON,
  `status`           VARCHAR(16),
  `source_file`      VARCHAR(255),
  `legacy_json`      JSON,
  PRIMARY KEY (`id`),
  CONSTRAINT `terms_status_vocab` CHECK (
    `status` IS NULL OR `status` IN ('proposed', 'attested')
  )
);

-- L6: "the term-to-statement links are derived from the statements".  Derived,
-- rebuildable, never source: recompute from the statements' term lists.
-- No FK on term_id: a statement naming a term the index does not hold is a
-- fact about the store, reported rather than refused (as load_terms reads it).
CREATE TABLE `statement_terms` (
  `statement_id` VARCHAR(64) NOT NULL,
  `term_id`      VARCHAR(64) NOT NULL,
  PRIMARY KEY (`statement_id`, `term_id`),
  CONSTRAINT `statement_terms_statement` FOREIGN KEY (`statement_id`)
    REFERENCES `statements` (`id`) ON DELETE CASCADE
);

CREATE INDEX `statement_terms_term` ON `statement_terms` (`term_id`);

-- L6: "negative findings | their own table, one row per search: statement,
-- corpus, query, date, outcome | authority".  L2/L3 statement 6: a negative
-- finding means "not found in what was examined", conditional on corpus and
-- search, never "does not exist".  L6 debt: the findings sit in two record
-- shapes in one file; `raw` keeps whichever shape a record had, whole.
CREATE TABLE `negative_findings` (
  `id`           VARCHAR(64) NOT NULL,
  `kind`         VARCHAR(64),
  `claim`        TEXT,
  `query`        TEXT,
  `scope`        TEXT,
  `hits`         VARCHAR(32),
  `statement_id` VARCHAR(64),
  `recorded_at`  VARCHAR(40),
  `raw`          JSON        NOT NULL,
  PRIMARY KEY (`id`)
);

CREATE INDEX `negative_findings_statement` ON `negative_findings` (`statement_id`);
