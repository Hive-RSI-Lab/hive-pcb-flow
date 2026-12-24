## 2026-12-24 [pcb][routing] The order of the joins left them open, not the board
Found on boards/optics-traffic, 2026-12-24. The maze finish left 53 joins open
on a 10-layer card and called each "no path on the grid". Round the clock chips
22 of 106 stayed open. A search with the pass's own routes gone found a way for
most of them: the first joins had taken the only gaps the later ones could use.
Ripping one route at a time did not help, because each route is ripped once and
goes back in the same place.

plan_routes now ends with a repair. It lifts the pass's own routes near each
open join, lays them again in up to 6 orders with the lost ones first, and
keeps an order only when fewer joins stay open. The clock corner went from 22
open to about 5. On 240 small random boards the open joins went from 277 to 16,
none got worse, and a separate geometry check found no short and no false join.

Pricing the pass's own routes as passable (as PathFinder does) was tried too.
With the repair in place it closed nothing more, so it was left out.

Lesson: "no path" after a one-by-one pass says there is no path in that order.
Try other orders on the few nets round it before a person moves a part.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_route_finish.py -k repair
