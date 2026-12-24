## 2026-12-24 [pcb] Supply balls compete for the same holes

A 676-ball FPGA at 1.0 mm pitch came out of route_escape with its signals
fanned out and 289 power and ground balls joined to nothing: route_escape
leaves plane nets alone, stitch_vias skips ball grids, and the router then put
slow signals' vias in the spots the supply balls needed.

Lesson: with 0.5 mm between holes a 1.0 mm field has one hole site per ball,
so placing supply vias one at a time strands the later balls. Place them all
together, right after the signals escape and the planes are poured, and before
any slow signal is routed. A ball still open needs something moved, so the
report has to say what stands in its spots.

`supply_balls` plans them as one integer program, writes to a copy, refills,
and keeps the board only if every planned ball reached its plane and DRC did
not get worse. On that FPGA it went from 289 open balls to 23 in 47 s, and
each of the 23 names the wires or the short plane that stops it.

Triage: now L2 | target L2 | owner scripts/supply_balls.py | status done | note tests/test_supply_balls.py (every ball joined; blocked, off-plane and shorted cases)
