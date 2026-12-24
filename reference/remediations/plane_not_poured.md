# plane_not_poured

The constraints plan a pour of a net on a layer and the board has no fill of that net there.
One finding per planes[] entry.

- Emitted by: scripts/check_current.py (`plane_region.judge`, #1623)   Gate: verify (P8)
- Severity: error when the net has a pad, via or track in the region to feed, or no pour on that
  layer at all; otherwise a warning. Fixer domain: plane.
- Fields on the violation: net, layer, region, others (the nets poured there instead, largest first).

## Why it matters
The layer still looks poured: a larger plane fills the space the island should have taken, and the
rail runs through whatever tracks are left. `plane_missing` sees this only for a power entry
declared `plane_fed` whose net has no fill anywhere.

## Is it real?
- A zone that is drawn but not filled counts as not poured. Refill and save first.
- A warning with `others` set is usually a rectangle left in the plan after the area was given to
  another net.

## Fix
1. Run planes_gen; if it reports the entry as poured, check the zone's priority against the plane
   around it (the smaller zone needs the higher one).
2. If the pour was dropped on purpose, take the entry out of `planes`.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1623
- scripts/lib/plane_region.py
