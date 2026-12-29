## 2026-12-29 [pcb][signal-integrity] The ground pour ran beside the fast pair
Found on boards/optics-lite's 100G PAM4 loops, 2026-12-24 (#2166). The pairs
were drawn and solved as microstrip, 0.24 mm over their plane. Then the ground
pour was filled on the same layer and stopped 0.10 mm from the wires, which is
all the clearance rule asks. A field solve of the board as filled showed part of
the signal turned into common mode; a pour kept 1.0 mm away with a strip left
between two rows of pads still did it, and one 2.35 mm away didn't. DRC,
check_diffpair and check_return_path all passed the first one.

Now a pour inside three plane heights of a pair declared at 10 Gb/s or more is a
diffpair_pour_beside warning from 1 mm along one wire, and a shorter stretch is
listed under the pair's pour_beside. Run on that board as it was, it names all
eight loops of the port.

Lesson: keep pours off a fast pair with a keepout, and solve the board with its
pours filled, not the pair alone. Three heights is a rule of thumb: it finds the
pour that hugs the pair, it doesn't clear one that is further off.

Triage: now L2 | target L2 | owner scripts/check_diffpair.py | status done | note tests/test_t2_diffpair.py, mutant diffpair-pour-beside
