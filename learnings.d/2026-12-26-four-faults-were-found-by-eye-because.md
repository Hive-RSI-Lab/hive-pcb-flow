## 2026-12-26 [pcb][checks] Four faults were found by eye because no check looked
Issue #1775. Four finished boards each carried a fault that every gate had
passed, and a person found it:

- A functional isolation gap sat right on its minimum while the parts left far
  more room. `check_isolation` now warns with `iso_at_floor`.
- A part on the board reached no row of the parts list to buy. `bom_cpl` now
  holds the list against every footprint on the board: a fitted part the
  position file lacks fails, a part with an order number that is marked out of
  the list warns (`bom_excluded_part`), and so does a hand-fitted part with
  nothing to buy it by (`bom_hand_unsourced`).
- Plated mounting holes were on no net, so their metal floated.
  `check_mounting` warns with `plated_hole_no_net`.
- Ten differential pairs could not leave an FPGA's ball grid, and it took two
  routing passes to see it. `place_metrics` now looks at each pair's balls and
  sides as soon as the parts are placed (`pair_balls_apart`,
  `pair_sides_apart`, `pair_side_crowded`). The count per side is a rule of
  thumb from two boards.

Lesson: a check that only compares with the minimum, or only reads the parts
its input lists, passes a board that a person would stop at. Compare with the
room there was, and count from the board itself.

Triage: now L2 | target L2 | owner scripts/place_metrics.py | status done | note tests/test_pair_escape.py
