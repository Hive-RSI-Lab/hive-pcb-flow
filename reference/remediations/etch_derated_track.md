# etch_derated_track

A power track that meets its IPC-2152 width as drawn but not once the fab's etch tolerance comes off
it. One warning per (net, layer), placed at the worst track.

- Emitted by: scripts/check_current.py (`etch_derated_tracks`, #1586)   Gate: verify (P8)
- Severity: warning. Fixer domain: router.
- Fields on the violation: pos, layer, net, width_mm (as drawn), etched_mm (width less the
  tolerance), required_mm, current_a, etch_tolerance_mm, tracks (how many tracks on that layer are
  this close), segment (start and end of the worst one).

## Why it matters
Outer copper etches narrower than drawn by a few hundredths of a millimetre. A track drawn at
exactly the IPC width carries its current at the temperature rise allowed, with nothing left over;
after etch it runs hotter than the budget the board was designed to.

## Is it real?
- `--etch-tolerance MM` sets the tolerance (default 0.05 mm, 1 oz outer copper; 0 turns the check
  off). Use the fab's stated figure if you have it.
- A rail that derives its width from its loads is not judged here, nor a power entry whose source
  is inferred.
- A track already under the IPC width is an `undersized_track` error, not this warning.

## Fix
1. Many tracks at exactly the IPC width (tracks > 1 on several nets): rules_gen writes the power
   track_width rule at exactly required_width_mm, and the router held every track to it, so the
   rule is the fix. Raise it by the tolerance and reroute; widening tracks one by one does not
   scale. The .kicad_dru is not a fixer's file to edit - put the change in OPEN.
2. Otherwise widen the track in `segment` (and the others on that layer) by at least the
   tolerance, or add a parallel track or pour.
3. If the margin is accepted (the fab holds a tighter tolerance), say so in the report with the
   fab's figure and re-run with that `--etch-tolerance`.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `etch_derated_tracks`; rules_gen.py's power track_width rule
