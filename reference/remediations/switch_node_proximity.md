# switch_node_proximity

Switch-node copper runs within SW_KEEPOUT_MM (2 mm) of a feedback or low-side gate-drive net on the
same layer. One warning per (switch node, victim net), at the closest point.

- Emitted by: scripts/check_current.py (`switch_node_proximity`, #1586)   Gate: verify (P8)
- Severity: warning. Fixer domain: router.
- Fields on the violation: pos, layer, net (the switch node), victim, gap_mm, min_mm.

## Why it matters
The switch node's edges couple through the gap into whatever runs beside it. A feedback trace
picks up the edge as noise on the regulator's error amplifier (jitter, a wrong output); a gate
drive picks it up as a false turn-on.

## Is it real?
- A victim is a net on a pin named like feedback (FB, ADJ, VSENSE) or low-side gate drive (LG,
  DRVL, ...), or a net named FB. A rail is not a victim: a net with an inductor, a power entry, or
  more than five pads.
- Inside a margin around a part with pads on both nets (the regulator itself) the gap is the
  part's own pin pitch and is not judged.
- See switch_node_spur for what counts as a switch node.

## Fix
1. Route the victim away from the node: the feedback divider near the regulator's FB pin, its
   track on the far side of the part or on another layer behind a ground plane.
2. Or shield it: a ground track or pour between the two.
3. Shrink the node's copper to what carries its current (see max_area_mm2).

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `switch_node_proximity`, `victim_nets`
