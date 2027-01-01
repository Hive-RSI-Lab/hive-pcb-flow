## 2027-01-01 [fab] Two holes the fab can't make passed
A 0.3 mm slot drawn on Edge.Cuts and a GND via drilled into a jack's slotted
hole passed every check. `dfm_check` held slots to JLC's 1.0 mm only when they
were in the drill file, and compared round holes only with round holes. KiCad's
DRC says nothing about either one.

`dfm_check` now runs a round cutter of the fab's width over what is cut out of
the board (`dfm_cutout_width`), and compares every round hole with every slot
whatever their nets (`dfm_hole_to_slot`).

Our own test board usbbuck4 had the second fault: a GND via sat in a shell slot
of its USB socket. Nobody had seen it, because the same net hides it from DRC.
The via is gone from the board, its generator and its 129 mutants; the shell pad
already joins the track to the plane.

KiCad writes a pin hole a few microns off round as a slot with no length. The
first version read a stock USB-C socket's pins, 0.44 mm apart, as a fault.

Lesson: a limit read for one file holds for the same thing drawn in another:
look for every place a slot can be drawn.

Triage: now L2 | target L2 | owner scripts/dfm_check.py | status done | note tests/test_dfm_cutouts.py
