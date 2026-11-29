"""An invented profile for the door's tests (Contract F, F.3 and F.6 point 3).

Importing this module points $BELEGWERK_DATA at a fresh temporary data folder
holding a profile of invented values, and clears $AUSSAGEWERK_STORE, so no test
reads the profile or the store of the person running it.  The owner token and
the name use a compatibility fixture (`mz`, "Owner"); all identity values
are invented.  The embeddings are on, because the tests hand in their own
embedder and never reach the endpoint.  Not a test module (the discovery
pattern is test*.py).

`use_profile(text)` writes another profile into a fresh data folder for one
test; `restore()` goes back to this one.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from door import profile  # noqa: E402

EMAIL = "aussagewerk-tests@example.invalid"
PROFILE = f"""\
[person]
name = "Owner"
email = "{EMAIL}"
owner_token = "mz"

[features]
embeddings = "openai"
"""


def data_folder_with(text: str | None) -> Path:
    """A fresh temporary data folder, with `text` as its profile.toml (None: none)."""
    folder = Path(tempfile.mkdtemp(prefix="aussagewerk-data-"))
    atexit.register(shutil.rmtree, folder, True)
    if text is not None:
        (folder / "profile.toml").write_text(text, encoding="utf-8")
    return folder


def use_profile(text: str | None) -> Path:
    folder = data_folder_with(text)
    os.environ[profile.DATA_ENV] = str(folder)
    os.environ.pop(profile.STORE_ENV, None)
    profile.reload()
    return folder


DATA = data_folder_with(PROFILE)


def restore() -> None:
    os.environ[profile.DATA_ENV] = str(DATA)
    os.environ.pop(profile.STORE_ENV, None)
    profile.reload()


restore()
