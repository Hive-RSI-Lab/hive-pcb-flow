# stale_override

An `overrides[]` disc on a power entry in constraints.json holds none of the net's tracks, vias,
pads or pour. The copper it was written for has moved, so the override narrows nothing.

- Emitted by: scripts/check_current.py (`stale_overrides`, #1586)   Gate: verify (P8)
- Severity: warning. Fixer domain: review (constraints.json is the owner's statement).
- Fields on the violation: pos, net, override (its index), near, radius_mm, current_a.

## Why it matters
An override lowers the current judged inside its disc, for example where a branch carries only one
load. Once the layout moves, the disc sits on empty board: it no longer excuses anything, and the
copper it was meant for is judged at the full rail current. A later edit can bring other copper
into the disc by chance and excuse it silently.

## Is it real?
- The disc is checked against the net's own copper only, filled zones included.
- Not judged on a power entry whose source is inferred.

## Fix
1. Find the copper the override was written for (its current_a and the branch it names) and move
   `near` onto it.
2. If that branch no longer exists, delete the override.
3. constraints.json is the owner's file: write the change in OPEN if you are not its owner.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `stale_overrides`
