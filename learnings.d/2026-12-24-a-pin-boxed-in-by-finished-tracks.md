## 2026-12-24 [routing][route-spot] A pin boxed in by finished tracks needs them searched together
A 10-layer FPGA card stalled with a few dozen open connections: route_finish
rips a few nets for one connection, and the ripped nets then took the same
way back. On that board route_spot, which prices the movable tracks in a
window instead of blocking on them, closed pins the one-at-a-time runs had
left open, with no new DRC error.

The same board held two vias 0.5 mm apart hole to hole, a figure meant for
pads. Fabs drill vias closer than that, and a `.kicad_dru` can say so for
vias alone; the routers now read that rule.

Lesson: when reruns of a router end on the same failures, change what is
searched together before you change the placement. And check which pairs a
spacing figure was meant for before every pair is held to it.

Triage: now L2 | target L2 | owner scripts/route_spot.py | status done | note tests/test_route_spot.py
