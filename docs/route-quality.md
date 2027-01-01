# Route quality: a layout judged as good, not only legal

DRC, the verify suite and check_diffpair say whether a routed board is
legal. None of them says whether it is a good layout. A DDR byte lane can be
matched to the picosecond and still be one long zig-zag. In the talk that
started this, a person steered a router through many rounds until that route
was compact. pcb-flow now does those rounds itself.

## `route_quality.py`: the score

Each routed net is compared with the shortest route it could have had: the
octilinear (0/45/90 degree) minimum spanning tree over its pads.

- **cost** = track length + 1.5 mm per excess via + 0.25 mm per excess bend.
  One via is free when no copper layer holds all the net's pads, and one
  bend is free per connection.
- **quality** = ideal / cost, at most 1.0.
- **Matched nets** (a `length_match` group or a diff pair) are measured
  against the longest member's shortest route. Meander up to that length is
  free; meander beyond it is charged. That is the zig-zag case.
- **Classes**: plane, diff_pair, matched, rf, high_speed, power, signal.
  Each class's score is sum(ideal) / sum(cost), so long nets weigh more.
  Each class also lists its worst nets.
- **Not judged**: pour nets, nets with fewer than two pads, and nets whose
  tracks cover less than half the ideal (not routed by tracks). A partial
  route never counts as a perfect one.

`--min-quality Q` turns each net below Q into a warning. The score is not in
the verify suite or in `bin/pcb-flow score`, because it measures taste, not
failure. The router acts on it (agents/router.md step 4a).

## `check_detours.py`: the part that is failure

A net at over twice its shortest route, and 20 mm or more past it, isn't
taste. `check_detours` (verify, P8) fails it (`trace_detour`), and warns from
twice and 10 mm, or 1.5 times and 20 mm. Matched nets are held to their set's
longest member, so length tuning passes. A power net past the error limit is a
warning, and every long one is listed (`rails_long`); one with half its pads
joined to one plane is only listed. A pad is joined to a zone on its own layer,
or through a via. A net with zones is held to the route its zones
leave over, and its runs under 10 mm (a pad's tie to its plane) don't count;
one whose zones reach or lie under every pad isn't judged, and is listed (`unjudged`). A net that is long on purpose goes into
constraints `detours_ok` with the reason and the longest track it explains
(`max_mm`); route_improve then leaves it as routed.

On 8 public boards the errors are 0 on five, 2 of 141 nets on OrangeCrab, 13 of
298 on ButterStick and 5 of 318 on HackRF One (control lines at 190 to 227 mm
where 76 to 100 would do). A board in KiCad 5's format is refused until it is
saved in a newer one: its pads can't be read.

Scores on the pinned boards as they stand:

| board | board score | diff_pair | power | signal |
|---|---|---|---|---|
| core | 0.686 | 0.660 | 0.627 | 0.694 |
| lite-main | 0.780 | 0.857 | 0.730 | 0.777 |
| hwde-led-test | 0.803 | - | 0.779 | 0.873 |

core's worst net is /linein/TAP_R: 58 mm of track against a 12 mm ideal,
with 12 vias and 87 bends.

## `route_detours.py`: a long net whose short way is full

route_improve runs this first (`--detour-seconds 0` leaves it out), because its
rounds never move another net's copper. It has three ways to look. The nets
check_detours gives as errors get the first way, then the second, worst net
first. The warnings get the same two after them, and the third way comes last,
for all.

**The net alone.** The whole net is laid again, up to 14 mm outside its pads,
and nothing else moves. Seconds a net.

**A strip along the new way.** On a crowded board the neighbours have to make
way, and there is no room to lay whole tracks again, so this moves only pieces
of them:

1. Find the net's way as if every track that may move would yield, at a price
   for crossing one (four prices, from 0.3 to 15 times the usual). If the net would be no
   better even with all of them gone, `left` says `copper that has to stay shuts
   its short way`, and neither search is run.
2. Cut the neighbours' tracks 2 mm either side of that way. The pieces inside
   move, the rest stays where it is. The strip grows only at the spots where
   the search is stuck.
3. A neighbour that can't be laid again, or comes out a finding, counts as a
   wall, and the way is looked for again, up to three times.

**A box round the pads.**

1. Take boxes round the net's pads, 4 to 14 mm wider than they are. The
   signal and high_speed tracks wholly inside may move. Power, poured, paired,
   matched, rule-sized, declared, kept and locked copper stays. So do a rail
   known only by its name, a net a rule keeps off a layer, and a net with no
   shortest route to hold it to (a lone pad's antenna track).
   A dead branch (track and vias that end at nothing, by route_cleanup's own
   rule) holds no net: the cleanup would take it off anyway. Other track that
   joins no pads does, past 1 mm of it: a loop, a via that joins no two
   layers, a second via beside another. That may be a guard ring, an antenna,
   a test via or a doubled one, and a reroute would delete it. When it is only
   a leftover of the router, name the net with `--free-net NET`.
   A moved net is laid at the width most of its track has, with its largest
   via, both read over the whole net even when only a piece of it moves. A
   short wide piece at one pin doesn't set the width of the rest.
2. Search the net and those tracks together (route_spot's negotiated search)
   until nothing crosses, once from this net alone and once from all the long
   nets with a pad in the box, since the first one cleared can take the way the
   next one needs. Then tighten: a neighbour takes its old copper back
   where it still fits, or a shorter new route.
   A search is given up after 20 rounds with no better one, or when its
   crossings spread: past 4 times the first round's by round 8, or past 300.
3. Drop a result that makes any other net a finding, or a worse one.
4. Read the best three with KiCad's DRC, zones refilled. One is kept only when
   the net's finding is gone or milder, no other net has a new or worse one,
   nothing comes unconnected, no DRC type grows and the board score rises.
   A tail the reroute left on a neighbour is cut off first, and a reroute that
   still leaves a stub, a loop or a spare via on a net is put back.
   When the search is over, check_current reads the board once: a net moved
   across a pour can cut it too narrow for its declared current, and DRC says
   nothing. If a net has a new or worse error there, the run finds the reroute
   that caused it, undoes it with every one kept after it, and searches on
   while there is time. A net whose current can't be read in 300 s is named in
   `current_not_judged`.
5. When the only way found cuts a pad off one of its thermal spokes, DRC
   refuses it. The search then runs again with that pad's spokes kept clear, up
   to three times. Only that pad's: with every pad's spokes kept, a crowded
   board has no way left.

Each way is tried at a 0.1 mm grid and then at 0.05 mm (a strip's way is always
looked for at 0.1 mm). A net that found no way is tried again after another one
has moved, while there is time.

**An inner `power` layer.** Every search stays off an inner layer the board
file types `power`. One is opened by itself, for the net alone and again for
strips, when the net is still an error without it and all of these hold:

- the layer carries track already;
- `constraints.json` has a `planes` list, and no entry in it is on that layer;
- `--layers` isn't given.

A try with the layer open is kept only when check_return_path has no new or
worse finding, on top of the readings in step 4. The net's row in `cleared`
has `opened`, and `layers_opened` gives the mm of track the layer has now. It
doesn't run check_si, which reads fast nets the constraints don't list: verify
does, later.

A `power` layer with track that isn't opened is named in `layers_left_out`
with its mm: a way may be free there. `route_detours --layers
F.Cu,In1.Cu,B.Cu` opens it; run check_return_path afterwards, since a track
cuts the plane it is laid in.

`left` gives the reason for each net check_detours still reports: `it stays:
...` (its own copper is on the list in step 1), `no box found a short way`,
`no strip found a short way`, `no short way with its neighbours held still`,
`out of time` or `N of M boxes ran past 40 s` (more `--seconds` may help), or
what was wrong with the last try read. `KiCad stopped counting: ...` is a board
with 199 or 499 faults of one type: KiCad lists no more, so a new one wouldn't
show and nothing is tried. `current_not_judged` names the nets whose current
couldn't be checked, with the reason; it is there once a reroute got as far as
that check. A `--keep-net` or `--free-net` that isn't
on the board is an error.

What it did on three finished layouts (2026-12-31, on a loaded machine;
check_detours errors + warnings; KiCad's DRC finds 0 before and after):

| Board | Before | After | Time |
|---|---|---|---|
| network switch, 219 routed nets | 6 + 5 | 0 + 0 | 10 min |
| audio core | 3 + 5 | 0 + 3 | 8 min, stopped by its limit |
| half-bridge power | 6 + 7 | 1 + 10 | 12 min, stopped by its limit |

On the half-bridge five nets came out shorter with no neighbour moved: `HTR2`
183 to 58 mm, `ETS_CLR` 186 to 118, `NTC3` 129 to 90, `HTRP3` 57 to 51 and
`AUX_RON` 42 to 7.5. The first three use the inner `power` layer. They were
errors and are warnings now, which is where the 10 comes from. `AUX_RON`, and
`TAP_R` and `VREF` on the audio core, each carried a dead branch the router
had left.
The error left is `PBUS_KN`, half of a matched pair, 73 mm long where its
matched set needs 34. Its two filter resistors sat far from the amplifier they
feed, and no reroute mends that: move the parts, then route. On the same board
with them beside the amplifier it is 4.6 mm.

The neighbours get more bends as they make way (check_route_style on the switch
50 + 141 to 48 + 153), and `route_cleanup.py --snap-only --dejog` after it
takes those out, with the ones the router left:

| Board | check_route_style before | After both | Clean-up time |
|---|---|---|---|
| network switch | 50 + 141 | 42 + 55 | 12 s |
| audio core | 70 + 90 | 3 + 48 | 2 min |
| half-bridge power (an earlier reroute, no inner layer) | 193 + 87 | 15 + 53 | 8 min |

DRC reads the same after the clean-up, and check_current has no more errors or
warnings than on the board before. check_detours can gain a finding at its
limit: on the switch one 20.37 mm net grew 0.03 mm and is a warning again. The
time limits are clock time, so a busy machine clears less in the same minutes.

## `route_improve.py`: the rounds, and when they stop

Each round:

1. Take the nets that waste the most (cost - ideal), four per round, from
   the signal, power and high_speed classes.
2. Rip them and route them again with route_finish's maze router. Other
   nets' copper is never ripped.
3. A net whose new route is no better gets its old copper back. If that old
   copper now runs into the new routes, the round is judged as routed.
4. Keep the round only if nothing comes unconnected, no DRC error or
   warning type grows, no net has a new or worse check_current error, and the
   board score rises. Otherwise restore the board as it was before the round.
   A rail whose current that check can't judge is never ripped.

It stops on its own after two rounds in a row that gained less than 0.002
(kept or not), when no candidate nets are left, or after 12 rounds. diff_pair, matched and rf nets
are left alone unless `--classes` names them, because their geometry is
deliberate and the maze router does not reproduce coupling or a length
target.

### On lite-main (pinned copy, scratch dir)

The run used the default settings on a load-55 machine and took about 50 minutes.

| | board | power | signal | diff_pair |
|---|---|---|---|---|
| before | 0.780 | 0.730 | 0.777 | 0.857 (not touched) |
| after | 0.810 | 0.858 | 0.793 | 0.857 |

- 12 rounds ran. Rounds 1, 3, 5 and 7-10 were kept.
- Round 2 gained (0.792 -> 0.801) but left one net unconnected, so it was
  restored whole.
- Rounds 4 and 6 were rejected. Rounds 11 and 12 gained too little
  (+0.0012 and +0.0007), so the run stopped there.
- The board ended DRC-clean with 0 unconnected, as it started.
- Partial restores: some rounds restored single nets (for example round 3
  put back 3 of its 4 nets). In others the old copper clashed with the new
  routes, so those rounds were judged as routed.
- Since that run, a clean round with any gain is kept. A gain under
  --min-gain now only counts toward stopping, so the last two rounds'
  small gains would stay.

## What it does not do yet

- **Matched nets and pairs are not re-routed.** The zig-zag DDR lane is
  scored (meander past the group's target is charged), but compacting it
  needs a router that keeps the length target: KRT's diff-pair pass, or a
  meander tool. That is the next piece.
- **Detours caused by placement** stay low after the loop. A net that has to
  go around a part needs a placement move, not a re-route.

