# switch_node_spur

A test point on a switching regulator's switch node hangs at the end of a chain of track that
serves only it, longer than SPUR_MIN_MM (0.5 mm). One warning per test point.

- Emitted by: scripts/check_current.py (`switch_node_spurs`, #1586)   Gate: verify (P8)
- Severity: warning. Fixer domain: placement (the test point).
- Fields on the violation: pos, layer, net, refs, spur_mm, max_mm.

## Why it matters
The switch node swings the full input voltage at the switching edge. Copper that hangs off it
without carrying current is an antenna: it adds area that radiates and capacitance that slows the
edge, for no benefit.

## Is it real?
- A switch node is a switch pin's net, a net named like one (`/pwr/SW`, `BUCK5_LX`) with an inductor on it,
  or a power entry with max_length_mm / max_area_mm2.
- The walk starts only at a track whose end lands in the test point's pad and stops where the
  chain reaches other node copper (a track that passes through the pad, or a T mid-track): a test
  point on the node copper itself is not a spur.

## Fix
1. Move the test point onto the node copper (the inductor pad's track or the pour) so no track
   serves only it.
2. Or drop the test point; probe the inductor pad instead.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `switch_node_spurs`, `switch_nets`
