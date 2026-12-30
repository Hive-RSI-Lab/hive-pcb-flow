## 2026-12-30 [routing][hdi] A route that starts inside its stub leaves a loose end
The FBGA-153 maze left 4 to 6 `track_dangling` warnings on its own tracks. A
route's ends are grid cells. An escape stub ends at 29.55, so the route began
at 29.5, inside the stub, and its first piece ended at 29.6, still touching
it. KiCad finds both ends of that piece on the one stub and calls it dangling,
though the net is joined.

`meet_tips` now starts such a route at the stub's tip. On four saved boards
that cleared all 18 warnings, with nothing disconnected and no new error.

Lesson: a record that isn't checked against a real run of its own test hides
what the test also asserts. The counts matched here; the loose ends didn't.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_hdi_route.py
