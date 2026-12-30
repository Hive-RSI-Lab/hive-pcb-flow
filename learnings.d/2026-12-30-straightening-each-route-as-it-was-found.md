## 2026-12-30 [routing][route-style] Straightening each route as it was found walled in later ones
`unbend` (21 Dec) redrew each route as soon as the search returned it, at the
same cost. The FBGA-153 maze then left 52 connections open where it had left
42, first pass 101 routed instead of 109. Nobody saw it: that change
re-recorded the small maze's counts and not this one's, and no CI job runs it.
On 600 small random boards it made no difference (953 open with it, 961
without), so small boards could not show it.

`plan_routes` now searches with the staircases in and straightens each route
once all of them are laid, on a grid with every other route in place. The FBGA-153
maze then leaves 37 open, from 48. WLCSP-49 leaves 2, from 1.

The straightened route keeps the vias it was laid with; only its tracks move. A
route laid after a rip-up may stand nearer its neighbours than the grid's
margin, so a grid built again found no span at its via and `path_to_ops` put a
through via there. On the FBGA-153 maze DRC took out 14 such routes in pass 1.
The plan's own routed/failed counts didn't show it: read `rolled_back` too.

Lesson: a step that only tidies goes after the steps that need the room, and a
router change is measured on every recorded maze, the slow one included.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_route_finish.py
