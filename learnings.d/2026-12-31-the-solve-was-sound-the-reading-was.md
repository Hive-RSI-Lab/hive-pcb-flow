## 2026-12-31 [sim] The solve was sound, the reading was not
A card's SFP and QSFP socket decks missed reciprocity (99.06% and 97.81% where P370
asks for 99), and it was put down to the solver: the mesh, the record, the losses. A
finer grid read worse. The same runs read across the ports' own 50 ohm ends gave 99.995%
and 99.989%. V and I on a feed strip are not all the power at that plane: narrow wires
beside the QSFP lanes had no port and carried some of it past the probes.

`sim_solve board` now reads both, says which of the two a miss is, and names the strips
beside the feeds that have no port, before the run too (`--deck-only`).

Lesson: when a result breaks a law the solver keeps, read it once more at the place the
solver itself defines before you change the solve.

Triage: now L2 | target L2 | owner scripts/lib/emboard.py | status done | note tests/test_emboard.py
