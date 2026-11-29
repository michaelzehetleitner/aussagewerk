#!/usr/bin/env python3
"""Serve the Werkbank (workbench) on 127.0.0.1: where Owner shapes the lists.

L6: a local service started at login like the Beleg viewer; every page made
on request through the door's read functions; its own write is the answers
file beside a list.  Owner's new Fassung goes through the door's waiting
reword; on his click on Eintragen at the Kontrollblick, and at /neu, an
entry through the door's own functions.  The package is system/werkbank/.

  python3 system/serve_werkbank.py [--port PORT] [--store STORE] [--viewer URL]

Port, store and the viewer's port come from the profile (Contract F, F.3:
services.werkbank_port, paths.aussagewerk_store, services.viewer_port); a flag
wins over $AUSSAGEWERK_STORE, which wins over the profile.  The Werkbank
writes in the owner's name, so it does not start without person.name and
person.email.
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from door import profile  # noqa: E402
from door.store import StoreError, default_store_root  # noqa: E402
from werkbank.server import Werkbank, serve  # noqa: E402  (after the path insert)


def main() -> int:
    parser = argparse.ArgumentParser(prog="serve_werkbank", description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, help="port on 127.0.0.1 (default: the profile's)")
    parser.add_argument("--store", type=Path, help="the store's root (default: the profile's)")
    parser.add_argument(
        "--viewer", help="the Beleg viewer's address, for the links into the PDF "
        "(default: 127.0.0.1 at the profile's services.viewer_port)",
    )
    args = parser.parse_args()
    try:
        # F.3.1: what the Werkbank needs of a person is asked at start.
        profile.person_name(), profile.person_email(), profile.owner_token()
        default_store = default_store_root()
        port = args.port or profile.port("werkbank_port")
        viewer = args.viewer or f"http://127.0.0.1:{profile.port('viewer_port')}"
    except (profile.ProfileError, StoreError) as error:
        print(f"serve_werkbank: {error}", file=sys.stderr)
        return 1
    serve(Werkbank(args.store or default_store, viewer, HERE / "aussagewerk.py", default_store), port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
