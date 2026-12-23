## 2026-12-21 [routing][route-style] The grid router drew staircases because a turn costs nothing
A tester's board came out of route_close full of one-cell steps (706 jogs
before its two stages, 1411 after). route_finish's search charges the same for
a step whether or not it turns, so among equally cheap paths it returns
whichever its heap reaches first, often a staircase, and every step becomes a
track of its own.

`unbend` now redraws each layer run as one diagonal and one straight piece
where every cell is one the search could have used and the total is no
dearer. It does not touch neck cells, ends or layer changes.

Lesson: when many answers cost the same, the one returned is arbitrary. If
one of them is better to look at or to build, say so in the cost or in a
pass after the search; a cleanup script at the end of the flow only repairs
part of it.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_route_finish.py, tests/test_hdi_maze.py
