## 2026-12-24 [routing][route_edit] The group router said "no path even with the other nets ignored" about a net that had one
On the network switch, `route_group` gave up on /LED2_1 and later on others.
The same net routed alone in seconds. `Router.search` retries when two vias of
its own path land too close together: it blocks one of the spots in the grid
and searches again. `find` builds a fresh grid for each net, so those blocks go
away. `group` keeps one grid per net for all its rounds, so every round left a
few more spots blocked, until a net had no way out and the whole group failed
with a message that blamed the board.

`group` now puts each net's own blocks back before every search. The left half
of the switch's LED and control nets (14 links) then closed in 23 rounds.

Lesson: a search that writes in its caller's grid needs a caller that puts it
back. When a router says a net has no path, route that net alone before you
move parts.

Triage: now L2 | target L2 | owner scripts/lib/mazeroute.py | status done | note tests/test_mazeroute.py runs twelve rounds with a too-close via in each and expects "still share", not "no path"
