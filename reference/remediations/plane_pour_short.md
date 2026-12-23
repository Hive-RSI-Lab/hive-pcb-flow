# plane_pour_short

A planned pour exists but leaves out a good part of the area planned for it. One warning per
planes[] entry.

- Emitted by: scripts/check_current.py (`plane_region.judge`, #1623)   Gate: verify (P8)
- Severity: warning. Fixer domain: plane.
- Fields on the violation: pos and bare_box (the largest part left out), net, layer, region,
  outline_cover (drawn zones over the usable area), fill_cover (fill over it), bare_mm2.

## Why it matters
Either the board changed after the pour was made (grown outline, moved block) and the pour did not
follow, or the pour was cut back by hand and the plan was not. In the second case the next
planes_gen run reads the plan and pours the plane over what was cut out for.

## Is it real?
- The usable area already leaves out other nets' copper with the zone's clearance, other nets'
  pours, no-pour rule areas, gaps under the minimum width and islands that hold no pad, via or
  track of the net.
- A larger planned plane of another net does not excuse the gap: it fills any space an island
  leaves.

## Fix
1. Not meant: run planes_gen again and refill.
2. Meant: put the cut-back in the plan (split the entry into the regions that are really poured).

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1623
- scripts/lib/plane_region.py
