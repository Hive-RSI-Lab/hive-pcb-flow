# route_style

check_route_style.py found copper that works but is not routed the owner's way:
straight and 45-degree traces with rounded corners allowed, no zigzags, no
chopped-up pieces (owner, from the g0-sense render and the 2026-12-21 review).

- Emitted by: scripts/check_route_style.py via verify_all.py (`kind: "route_style"`).
  `arc`, `angle`, `fold`, `square` and `neck` findings are severity `error` and fail the
  verify gate until fixed or waived (owner, 2026-10-08 and 2026-12-25). `jog`, `split`
  and `width` are warnings up to 2 of them on one net and layer, and an `error` past that (owner, 2026-12-21). When they add up to
  more than 5 % of all the pieces (and at least 10), one `board` error is raised too.
  `style` in check_route_style.json holds segments, arcs, corners, off_angle, folds,
  squares, necks, square_slow, necks_slow (the same two shapes on slow nets: counted,
  never a finding), jogs, splits, width_steps, flagged and `score` = 1 - flagged / tracks.
- Upstream: route_cleanup.py pass 3 (`--snap-only` in the routing stage) already rewrote
  every off-angle segment it could. Its report's `off_angle_left` says why each survivor
  stayed: `blocked` (every dogleg and Z route hits foreign copper, an edge or a keepout;
  `by` names it) or `kept_net` (a diff-pair member or a `--keep-net`). A segment another
  same-net item joins mid-length is cut at the joint and each piece snapped, so tees are
  no longer left. It also merges the needless jogs its own legs make (`jogs_merged`).
- Fixer domain: router   Scripts you may use: route_edit.py, kc.py, render.py,
  route_cleanup.py
- Fields: one violation per (net, layer, style). `style` is `arc`, `angle`, `fold`,
  `square`, `neck`, `jog`, `split`, `width` or `board` (no net); every instance is an
  entry of `items` with `pos`, a detail in `msg` (arc radius, heading in degrees, the angle a fold closes to,
  jog sidestep in mm, the two widths) and the track `uuid`.

## Is it real?
- arc: a rounded corner and a rounded length-tuning bump pass (`corners` counts them), so
  a finding is a curve the trace itself runs on, or an arc with a loose or kinked end. A
  curve a net needs (an RF feed the constraints ask for) is real intent: leave it and
  recommend a waiver in the review, do not straighten it.
- angle: flagged only when the heading is more than 1 degree off a multiple of 45 AND
  the far end lands more than 0.01 mm off that heading, so coordinate rounding on a short
  stub is not a finding. A short escape into a rotated part's pad can be at the pad's
  angle on purpose; check the render before you move it. A bend or taper drawn as three
  or more short pieces passes, and so does a piece wholly inside a pad or via.
- fold: two pieces meet at less than 89 degrees with bare board in the notch between
  them, so the trace runs back beside itself. Usual cause: a trace leaves a pad at 45
  and then goes back past it. On a fast net the notch is also a short stub of extra
  copper. Not flagged: a branch off a trace that runs on, two traces out of one pad or
  via, a notch that the net's own pour, pad, via or another track fills.
- square: two straight pieces of a fast net turn 90 degrees in one step, with bare board
  in the inner corner. A fast net is a differential pair (constraints `diff_pairs`, else
  found by name), an `rf` net, or a `high_speed` net with `impedance_ohm`. The corner is
  wider than the trace, so the impedance dips there; how much it matters grows with the
  signal's speed. On USB at 12 Mbit/s it is about looks alone.
- neck: a fast net's trace jumps to 1.5 times its width or more at a bare joint, with
  square shoulders. Often a wide connector-side trace that narrows to pass the FPGA's
  balls. Not flagged: a joint where a teardrop, a pour or any other copper of the net
  covers a shoulder. If the board has teardrops there, check that its zones are filled.
- jog: s1 and s3 on the same heading, joined through a short s2 at two joints with no
  pad or via, and a sidestep under max(track width, 0.25 mm). A sidestep that small does
  not clear anything, but look for a foreign pad or via next to it before you flatten it.
- split: two pieces of one width run on in one heading with nothing at the joint. Always
  safe to join; it changes no copper.
- width: the width changes by a hair (0.2 into 0.201 mm) at a bare joint. A rounding
  remnant, not a neck-down. A real neck-down is a bigger step and isn't flagged.
- board: no single place to fix. The routing as a whole is full of small steps.

## Fix ladder (cheapest first)
1. Jog: run `route_cleanup.py --pcb <board> --snap-only --dejog --constraints
   <board dir>/constraints.json`. It merges every needless jog whose straight (or
   dogleg) replacement keeps clearance, and leaves diff pairs and kept nets alone
   (`jogs_merged`; on hifi-receiver-2 core it cleared 1392 jogs to 165, DRC clean
   before and after). A staircase of many small steps is pulled straight as one run,
   never more than 3 mm off its old line. It asks each .kicad_dru clearance rule only
   for the parts, nets and layers the rule names. By hand, for one it left: remove s2 (its `uuid`) and the two
   legs, then add_track one straight segment from s1's far end to s3's far end when
   that line stays clear of other nets. Two route_edit invocations: removes first,
   adds second.
2. Off-angle segment: run `route_cleanup.py --pcb <board> --snap-only --constraints
   <board dir>/constraints.json` first; it picks the
   clear route for you. For what it leaves: a `blocked` one - reroute that span on a 45
   grid, or move `by` aside first, since every simple route hits it.
3. Fold: remove both pieces at `pos`, then add one that leaves the pad (or the piece
   before) toward where the trace is going. When a neighbour blocks that side, leave the
   pad on another side and turn in steps of 45. route_cleanup.py doesn't fix these.
   Arc with no stated intent: replace it with straight and 45-degree legs, rounding only
   the corners between them.
   Square: remove both pieces, then add_path the same way round with the corner cut by a
   45-degree piece at least a trace width long. For a pair, cut both traces and measure
   check_diffpair again: the outer trace gets longer than the inner one.
   Neck: first ask if the wide part can be drawn at the narrow width, or the step moved
   onto a pad or via. If neither, fill the shoulders: a small zone of the net over the
   joint, solid pad connection, clearance 0, drawn from the wide trace's edges to the
   narrow one's over about three times the width difference. route_teardrops.py doesn't
   do joints between two traces, and route_edit has no op for a zone.
4. Split: step 1's command joins these too (`splits_joined`), on every net including the
   kept ones, since the copper doesn't move. Width: remove both pieces, then add_track one
   piece from far end to far end at the net's own width.
5. Board: run step 1 first, then fix the nets with the most findings. If it still fails,
   the router's grid or the placement made the steps: re-route those nets, don't waive it.
6. A net with many findings (a whole bus or a net route_auto left wandering): stop editing
   and tell the orchestrator the net wants a re-route; give net and layer.

## Do not
- Do not put `remove <uuid at P>` and an `add_*` at position P in ONE ops file:
  route_edit adds before it removes, the add is deduped and the file rolls back. Two
  invocations.
- Do not trade a style warning for a DRC error: a straighter track closer to a pad than
  the clearance is worse than the jog it replaced.
- Do not straighten copper a net needs. An RF feed's arc, or a length-matched or
  diff-pair net's meander, is waived per net in `reports/verify-waivers.json`:
  `{"check": "check_route_style", "kind": "route_style", "net": "<net>", "reason": "...",
  "approved": "<who> <when>"}`. Say why the geometry is intent, not leftover. The
  `approved` line is the person's sign-off: until they give it, ask; a placeholder
  (PENDING, TBD, N/A, the `<who> <when>` template) makes the gate refuse the file.

## Verify
```
bin/pcb-flow route_edit --pcb boards/<ws>/kicad/<board>.kicad_pcb --ops work/fix/ops.json --out-report work/fix/edit.json
bin/pcb-flow check_route_style --pcb boards/<ws>/kicad/<board>.kicad_pcb --constraints boards/<ws>/kicad/constraints.json --out work/fix/style.json
bin/pcb-flow kc drc boards/<ws>/kicad/<board>.kicad_pcb --parity --all-track-errors --refill --out work/fix/drc.json
```

## Sources
- Owner routing preference from the g0-sense render: straight and 45-degree traces, no
  needless arcs (docs/competitive-research.md, backlog item 9)
- scripts/check_route_style.py - thresholds and the score
- reference/remediations/track_dangling.md - route_edit adds before
  it removes
