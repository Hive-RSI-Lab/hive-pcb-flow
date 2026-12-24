## 2026-12-24 [routing][checks] One capacitor's spacing rule was held against the whole board

Lesson: a design rule with a condition is asked for the two items at hand,
never folded into the board's floor. Folding it in looks safe, because it can
only be stricter, but then nearly every legal fix is refused and nobody sees
why.

PCB-0024-A (lumina-flash) had 525 needless jogs, the 0.1 mm stairs a grid
router leaves. `route_cleanup.py --dejog` took out almost none of them. Its
clearance model had read a 0.5 mm package rating, written for two capacitors,
and a 0.6 mm rule, written for the 48 V net, as the clearance of every track
on a 0.15 mm board. No straight route was 0.5 mm clear of its neighbour, so
each jog stayed, with no word about the rule.

Three changes:

- `PairRules` asks each conditioned, per-net or per-layer clearance rule for
  the pair at hand. As in KiCad the last rule that holds decides, so a later
  rule can waive an earlier one. Where a condition can't be read, the largest
  value counts.
- After the single merges, whole runs are pulled straight. In a staircase,
  taking out one step alone runs into the next track; taking out all of them
  doesn't.
- A run may move 3 mm at most. Past that it is a new route.

On that board 28 jogs are left of 525 and the KiCad rule check is clean
before and after.

Triage: now L2 | target L2 | owner scripts/route_cleanup.py | status done | note tests/test_route_snap45.py (a part's rule holds at that part only, a net's for that net only, a later rule waives an earlier one, a long staircase is pulled straight)
