# plane_region_off_board

The rectangle the constraints plan for a pour (`planes[].region`) lies outside the board outline.
One finding per planes[] entry.

- Emitted by: scripts/check_current.py (`plane_region.judge`, #1623)   Gate: verify (P8)
- Severity: error when 90 % or more of the region is off the board; warning when half of it is, or
  when it reaches more than 1 mm past the outline's bounding box. Fixer domain: review (the entry
  is wrong, not the copper).
- Fields on the violation: net, layer, region, outside (share of the region), past_mm.

## Why it matters
planes_gen clips the region to the outline, so what is outside is never poured and nothing says so.
The usual causes are a region written from (0, 0) on a board drawn at (100, 100), and a board that
shrank or gained a notch after the plan was written.

## Is it real?
- A region that covers the whole board is a full pour drawn oversize and is never reported.
- The coordinates are KiCad page coordinates in mm, not relative to the board corner.

## Fix
1. Rewrite the region in page coordinates inside the outline; drop `region` for a whole-board pour.
2. Run planes_gen again, then re-run this check.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1623
- scripts/lib/plane_region.py
