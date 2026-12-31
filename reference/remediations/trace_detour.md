# trace_detour

check_detours.py found a net whose track takes the long way round: much more
copper than the shortest 0/45/90 route between its pads.

- Emitted by: scripts/check_detours.py via verify_all.py (`kind: "trace_detour"`).
  Error: over 2 times the shortest route and 20 mm or more past it. Warning: over
  2 times and 10 mm, or over 1.5 times and 20 mm. A power net past the error limit is a
  warning (none if half its pads are joined to one plane), and every long one is listed under
  `rails_long` in the report. Nets it could
  not judge are under `unjudged` with the reason.
- Fixer domain: router   Scripts you may use: route_improve.py, route_detours.py, route_edit.py,
  route_quality.py, pin_swap.py, place_improve.py
- Fields: one violation per net. `length_mm` (track), `ideal_mm` (shortest route, or
  the longest member's in a matched set), `ratio`, `net_class`; `pos` is the piece of
  track farthest from the net's own pads: look there for where it wandered.

## Is it real?
- Look at the net in a render first. A trace that leaves for another corner of the board
  and comes back is real, and so is one that circles a part it could pass on another layer.
- A net tuned to a length but not declared reads as a detour. Declare the group
  (`length_match`, `length_groups` or `diff_pairs`): the check then holds it to the
  group's longest member.
- A star (each pad on its own trace from one point) and a fly-by line that must visit its
  parts in a fixed order both need more copper than the shortest tree. That is right when
  the datasheet or the layout rule asks for it: declare it, below.
- A power rail reads as a signal when its name says more than the rail (`VDD_SENSOR_A2`)
  and it feeds fewer than two pins named as a supply. If it carries supply current, give
  it a `power` entry in constraints.json.
- A net that is long on purpose (a printed heater, a test coupon, a loop round the board,
  a line kept out from under a shield) is not a fault. Declare it, below.

## Fix ladder (cheapest first)
1. `route_improve.py --pcb <board> --constraints <board dir>/constraints.json`. It first
   runs route_detours: for each net reported here, the signal tracks in its short way are
   searched together with it, so they shift and the net goes through. Then it rips the most
   wasteful nets and routes them again. Both keep a change only if nothing gets worse. Run
   check_detours again. On a board route_improve already ran on, `route_detours.py` with
   the same two arguments does the first part alone.
   `facts.detours.left` in the report gives each net still reported, with the reason. For
   `out of time` or `N of M boxes ran past 40 s`, raise `--detour-seconds` (route_detours:
   `--seconds`). `it stays: it has a loop, a stub or a test via` protects copper that may be
   there on purpose. Look at it: if it is a leftover of the router, add `--free-net NET`.
   `copper that has to stay shuts its short way` is a placement or pour question: go to 3.
   Then run `route_cleanup.py --snap-only --dejog` with the same arguments: the tracks that
   made way come out with small sidesteps, which check_route_style counts.
2. Still long: `route_edit.py` with a `reroute` op on that net and the region its
   shortest route crosses. It rips the signal tracks in the way and puts each back.
3. Still long: the way is blocked by placement or pin order. Swap pins that may be
   swapped (`pin_swap.py`) or move the part in the way (`place_improve.py`, or a
   placement change), then route again.
4. Long on purpose: add it to constraints.json with the real reason and `max_mm`, the
   longest track that reason explains (a little over what is routed now, not a round
   number far above it). Past `max_mm` the net fails again:
   `"detours_ok": [{"net": "/coupons/CH*", "max_mm": 85, "reason": "stackup test coupons"}]`
   "The router did it" is not a reason. Don't declare a net to get past the gate.

## Verify
```
bin/pcb-flow check_detours --pcb boards/<ws>/kicad/<board>.kicad_pcb --out work/fix/detours.json
```
DRC must not gain errors, and the net must still be fully connected.

## See also
- scripts/check_detours.py - thresholds; docs/route-quality.md - the score behind it
- reference/remediations/route_style.md - the shape of the trace, not its way
