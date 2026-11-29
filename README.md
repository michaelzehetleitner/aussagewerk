# Aussagewerk

Aussagewerk is a local statement store for research: statements retain their
verbatim evidence, human review and history. Belegwerk supplies verified
source passages; the Werkbank (workbench) lets the owner shape waiting drafts
and review what will enter. Agents propose; humans attest faithful rendering.

This public alpha initially supports macOS on Apple Silicon with Python
3.12 and Dolt available on `PATH`. The Python application uses the standard
library. Keep this repository beside the compatible Belegwerk component
repositories. The shared installation procedure is
[Belegwerk's manual](https://github.com/michaelzehetleitner/belegwerk-door/blob/v0.1.0-alpha.6.1/INSTALL.md).

## Separate application and private data

Choose a private data folder outside all application repositories. Set
`BELEGWERK_DATA` to that folder and create its `profile.toml` with your own
identity. The values below are invented and must be replaced:

```toml
[person]
name = "Example Researcher"
email = "researcher@example.invalid"
owner_token = "owner"

[paths]
aussagewerk_store = "aussagewerk"
cache = "cache"

[features]
embeddings = "off"

[domain]
variant = "research"

[services]
door_port = 8765
viewer_port = 8791
werkbank_port = 8796
```

Relative profile paths resolve inside the private data folder. `--store`
overrides the profile for an explicit command; `AUSSAGEWERK_STORE` overrides
the profile without changing it. The default data folder is
`~/Belegwerk-Daten`. The application never falls back to a checkout store or
checkout credentials. New stores use token `owner`; existing private stores
can retain a legacy `mz` token through their profile.

After creating your private profile, these commands show the interface and
preview creation. Run from the application directory:

```sh
export BELEGWERK_DATA="$HOME/Belegwerk-Daten"
python3.12 system/aussagewerk.py instructions
python3.12 system/aussagewerk.py --help
python3.12 system/aussagewerk.py create
```

Only add `--write` to `create` after checking the displayed private destination.
Creation requires an absent or empty folder. The application and private
store have independent Git histories; never push the private store to the
public source repository.

You are responsible for backing up your private data, configuration and credentials using tools and storage you choose. The project does not provide, configure or monitor backups. We recommend arranging your own backups before changing or moving an existing installation.

## Read and review

```sh
python3.12 system/aussagewerk.py ask measurement
python3.12 system/aussagewerk.py statement show S-1
python3.12 system/aussagewerk.py waiting list
python3.12 system/serve_werkbank.py
```

Werkbank listens on loopback using the profile's port (default 8796).
Document evidence requires the local Belegwerk door; a running workbench
alone does not establish verified evidence. Writes use explicit human
instruction and preview/write guards. Reading the runtime brief is required
before agent use. Default embeddings are off; lexical reads require no model
API. Meaning search is optional and may send query and statement text to the
configured external embedding provider when deliberately enabled. A shared profile
with `features.embeddings = "ollama"` enables local paper search in Belegwerk and
local statement embeddings here. Both use the fixed multilingual
`qwen3-embedding:0.6b` model through `embeddings.ollama.url` (default
`http://127.0.0.1:11434`). No extra Python package or API key is needed; install
Ollama and its model separately using the [shared guide](https://github.com/michaelzehetleitner/belegwerk-door/blob/v0.1.0-alpha.6.1/INSTALL.md#10-optional-embeddings).
Only loopback HTTP is accepted, proxies/redirects are disabled, and failures never
fall back to OpenAI. Embeddings remain off unless explicitly enabled.

With that local profile, `index --status --json` reports missing statement vectors
without embedding; `index --json` builds them. Reads such as
`ask "Did wider gaps accelerate completion?" --also "Verkürzten größere Abstände die Sortierzeit?" --mode semantic --json`
refresh changed wordings and use the same bilingual ranking as the existing
meaning search. Local calls report zero API spend. Model-specific cached vectors
survive provider switches; committed batches survive interruption. The derived
index remains separate from the authoritative statement database. Indexing does
not enter waiting drafts or attest statements.

The six [system-description pages](docs/system-description/L1_narrative.md)
explain the statement/evidence model, human authority, acts and storage.
[The service example](ops/werkbank.plist.example) must be filled with your
own absolute paths before it is installed; it is not an installer.

## Validation

The test fixtures are invented. Tests isolate their profiles and stores in
temporary folders and inject fake evidence/embedding clients. The Python
suite runs with `python3.12 -B -m unittest discover -s system/tests`; Dolt
cases require the Dolt executable. Browser tests require a separately
available Playwright environment and are not part of the basic Python setup.

Source use is governed by GNU Affero General Public License version 3 only.
Academic purpose does not restrict company use. Your documents, credentials
and private statement data remain yours and are not part of source sharing.
Report alpha issues through this repository's GitHub Issues.

## For maintainers

Before a public push, activate `git config core.hooksPath .githooks` and run `python3 scripts/check_public_release_files.py --history --data "$BELEGWERK_DATA"` with an external private-data profile. The check reports locations/categories without matched values.
