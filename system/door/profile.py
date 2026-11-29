"""The profile: who runs this Aussagewerk, where its store is, which ports.

The format is Contract F's (the profile agreement shared by the Belegwerk
components, F.3):
one TOML file per person, `<data>/profile.toml`, the data folder being
$BELEGWERK_DATA or else ~/Belegwerk-Daten.  The Aussagewerk reads only its own
sections (F.4) — person, paths.aussagewerk_store and paths.cache, services,
features.embeddings, domain — and ignores every key it does not know.  Paths
are relative to the data folder unless absolute; `~` is expanded.

Precedence (F.3.1): command-line flag > environment variable > profile >
generic default.  A generic default here is a port, a switch or a folder name
under the data folder, never a person's value: there is no default name,
e-mail or home path, and what needs one refuses and names the key.

Application checkouts contain code only. With no explicit store path, the
store is `<data>/aussagewerk`, including when no profile file exists.

The file is read once per process (F.3.1, "read at start"); `reload` is for
tests.
"""

from __future__ import annotations

import functools
import os
import re
import sys
import tomllib
from pathlib import Path

DATA_ENV = "BELEGWERK_DATA"
DATA_DEFAULT = "~/Belegwerk-Daten"
STORE_ENV = "AUSSAGEWERK_STORE"
PROFILE_FILE = "profile.toml"

REPOSITORY = Path(__file__).resolve().parents[2]

# Generic defaults (F.3, F.2): ports, switches, folder names under <data>.
GENERIC = {
    ("person", "owner_token"): "owner",
    ("paths", "aussagewerk_store"): "aussagewerk",
    ("paths", "cache"): "cache",
    ("services", "door_port"): 8765,
    ("services", "viewer_port"): 8791,
    ("services", "werkbank_port"): 8796,
    ("features", "embeddings"): "off",
    ("domain", "variant"): "research",
}
EMBEDDINGS = ("off", "openai", "ollama")

# The owner token is stored in VARCHAR(16) columns and as `<token>+llm`, and
# goes into a new store's CHECK clauses: lower-case letters, digits, `_`.
OWNER_TOKEN = re.compile(r"^[a-z][a-z0-9_]{0,11}$")
EMAIL = re.compile(r"^[^\s<>@]+@[^\s<>@]+$")


class ProfileError(Exception):
    """The profile cannot be read, or lacks a value the act needs."""


def data_folder() -> Path:
    return Path(os.environ.get(DATA_ENV) or DATA_DEFAULT).expanduser()


def profile_path() -> Path:
    return data_folder() / PROFILE_FILE


@functools.cache
def load() -> dict:
    """The profile's tables, or {} when there is no profile file."""
    path = profile_path()
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ProfileError(f"{path}: {error}") from error


@functools.cache
def warn_once(message: str) -> None:
    print(f"aussagewerk: {message}", file=sys.stderr)


def reload() -> None:
    load.cache_clear()
    warn_once.cache_clear()


def exists() -> bool:
    return profile_path().is_file()


def given(section: str, key: str):
    """The profile's own value, or None; a section that is not a table counts as absent."""
    table = load().get(section)
    return table.get(key) if isinstance(table, dict) else None


def value(section: str, key: str):
    found = given(section, key)
    return GENERIC.get((section, key)) if found is None else found


def resolve(raw) -> Path:
    path = Path(str(raw)).expanduser()
    return path if path.is_absolute() else data_folder() / path


def wrong(key: str, what: str) -> ProfileError:
    return ProfileError(f"{key} in {profile_path()} {what}")


# --- what the Aussagewerk takes (F.4) -----------------------------------------


def store_root() -> Path:
    """Explicit store environment, else the profile/data-folder location.

    Refuse a configured store inside the application checkout. Creating a
    store is a separate, explicit act; resolving its path never creates it.
    """
    env = os.environ.get(STORE_ENV, "").strip()
    path = Path(env).expanduser() if env else resolve(value("paths", "aussagewerk_store"))
    path = path.resolve()
    if path == REPOSITORY or REPOSITORY in path.parents:
        raise ProfileError(
            "The statement store must live outside the application checkout; "
            f"set ${STORE_ENV} or paths.aussagewerk_store in {profile_path()} "
            "to a private data directory"
        )
    return path


def cache_dir() -> Path:
    """paths.cache + /aussagewerk: where rebuildable pages go (F.2)."""
    return resolve(value("paths", "cache")) / "aussagewerk"


def port(name: str) -> int:
    found = value("services", name)
    if not isinstance(found, int) or isinstance(found, bool) or not 0 < found < 65536:
        raise wrong(f"services.{name}", f"must be a port number, not {found!r}")
    return found


def owner_token() -> str:
    """The role token the store keeps for its owner (F.3, F.8 point 1)."""
    token = value("person", "owner_token")
    if not isinstance(token, str) or not OWNER_TOKEN.match(token):
        raise wrong(
            "person.owner_token", f"must be 1–12 lower-case letters, digits or _, not {token!r}"
        )
    return token


def person_name() -> str:
    """person.name, shown in labels; a person's value, so there is no default."""
    name = given("person", "name")
    if not isinstance(name, str) or not name.strip():
        raise wrong("person.name", "is missing; it names the owner in labels")
    return name.strip()


def person_email() -> str:
    """person.email, the author of the store's commits; no default."""
    email = given("person", "email")
    if not isinstance(email, str) or not EMAIL.match(email.strip()):
        raise wrong(
            "person.email",
            f"is missing or not an e-mail address ({email!r}); the store's commits "
            "need it as their author, so nothing was written",
        )
    return email.strip()


def embeddings() -> str:
    found = value("features", "embeddings")
    if found not in EMBEDDINGS:
        raise wrong("features.embeddings", f"must be one of {', '.join(EMBEDDINGS)}, not {found!r}")
    return found


def domain_variant() -> str:
    return str(value("domain", "variant"))


def genitive(name: str) -> str:
    """German possessive of a name: Owners, Annas — Hans’, Max’, Fritz’."""
    return name + ("’" if name[-1:] in "sßxz" else "s")
