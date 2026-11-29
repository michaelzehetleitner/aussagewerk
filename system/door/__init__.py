"""The door — the one way anything is read from or written into the store.

L4 and L5 name the door as the single crossing: every act (Ingest, Select,
Apply) and every read (the answering of questions) goes through it, whoever
stands on the other side.  This package holds the door's code; the command
line that calls it is ``system/aussagewerk.py``.

What is here today is the read side only:

  ask    the discussable set on a word or topic, with Belege and printed pages
  notes  the notes Owner left while ruling, on their statements

Neither writes anything.  Reading the store is not an act (L4).
"""
