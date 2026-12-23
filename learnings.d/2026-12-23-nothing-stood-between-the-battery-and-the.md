## 2026-12-23 [power][check] Nothing stood between the battery and the short

The failure list had "no overcurrent protection on VBUS or battery" with no
check behind it: `check_esd` only noted a fuse ahead of a TVS, and nothing
asked for one (#1627). Run over 21 boards with a netlist, 14 have a power input
that reaches a load bare, most of them a USB-C or screw terminal input.

Lesson: a rule about what must be in series has to walk the current's path, and
the path is in the netlist: most board files carry no pin names, so a walk over
pads can't tell a regulator's input from its output. Which end is the input also
has to be worked out: a fuse looks the same from both sides, and the four output
terminals behind it first read as four unfused inputs.

`check_power_path` now warns `input_unfused`, with the input, the first load it
reaches and what to put between them. A limit off the board is a waiver.

Triage: now L2 | target L2 | owner scripts/check_power_path.py | status done | note tests/test_input_fuse.py; mutant input-unfused
