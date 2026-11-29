#!/usr/bin/env python3
"""The Aussagewerk's door, from the command line.

L6: the door is a command the agent or Owner runs.  This file is only the entry
point; the commands live in system/door/ and each says which act of L4 and
which seam of L5 it realizes.

  aussagewerk.py ask <word> [<word> ...]   answer from the discussable set
  aussagewerk.py derivation <id>            read a conclusion and its premises
  aussagewerk.py statement show <id> ...    read statements and their direct links
  aussagewerk.py belege --doc <doc_id>      every statement with a Beleg in one document
  aussagewerk.py waiting list | show <note> what waits in the waiting room, as written
  aussagewerk.py segmentations ...          create, change or read draft segmentations
  aussagewerk.py notes                     show the notes, on their statements
  aussagewerk.py statement note ...         set or replace a mutable record note
  aussagewerk.py statement attest ...       Owner directly attests a proposed statement
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from door.cli import main  # noqa: E402  (after the path insert, on purpose)

if __name__ == "__main__":
    sys.exit(main())
