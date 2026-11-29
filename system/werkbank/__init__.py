"""The Werkbank (workbench): where statements with their Belege are shaped.

L2: Owner's screen onto the lists in the waiting room and the sets drawn from
the store, each Beleg with its context and a link into the Beleg viewer.  L5:
a party of its own; it reads the Aussagewerk only through the door's read
functions and writes nothing of its own but the answers file.  Owner's new
Fassung of a draft goes to the door's `waiting reword`, his alternative to a
draft to the door's `waiting_alternatives`; on his click on
Eintragen at the Kontrollblick (list_entry.py) the door's own function
enters the list's selection as his; on his click at /neu (entry.py) the
door's own functions enter a statement he composed in the Beleg viewer.
L6: a local service on 127.0.0.1, every page made on request, nothing
stored.
"""
