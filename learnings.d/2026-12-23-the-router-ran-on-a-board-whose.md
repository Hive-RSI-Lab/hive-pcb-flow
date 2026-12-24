## 2026-12-23 [route][planes] The router ran on a board whose planes were never poured

A board was autorouted before `planes_gen.py` had poured its planes. The
route finished with 0 DRC errors, and verify then failed 71 times: with no
plane to use, the router ran power on the inner layers at outer-layer widths
(42 current, 8 power path and 3 decoupling failures) and left the back layer
unused. The whole route was thrown away. The order was written in
agents/router.md, and nothing checked it.

route_auto now builds the plan `planes_gen` would make and compares it with
the board after the refill. A planned plane with no fill stops the run before
the DSN export, with the net, the layer and the `planes_gen.py` command.
`--no-planes` goes ahead on purpose, and `"planes": []` says a board has none.
Where no plan is written, planes_gen's defaults are only a guess, so a ground
pour on another layer or another net's plane on that layer counts as poured.
The 32 pinned, golden and built boards it was tried on all pass.

Lesson: a step that only works after another step checks that the other step
was done, and names the command that does it; an order written in a guide is
skipped by whoever starts in the middle.

Triage: now L2 | target L2 | owner scripts/route_auto.py | status done | note tests/test_route_planes_first.py: no zones, one missing, unfilled, wrong region and a teardrop refused; poured, --no-planes, planes [] and other real stackups run (#2102)
