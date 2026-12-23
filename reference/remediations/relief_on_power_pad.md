# relief_on_power_pad

A part whose pads carry a rail's current reaches the pour only through thermal-relief spokes, and
the spokes together are narrower than the IPC-2152 width for that current. One warning per part.

- Emitted by: scripts/check_current.py (`relief_on_power_pads`, #1586)   Gate: verify (P8)
- Severity: warning. Fixer domain: plane (the zone's pad connection).
- Fields on the violation: pos, layer, net, refs, spoke_mm (spoke width summed over the part's
  pads and layers, as copper on `layer`), required_mm, current_a (the part's current, else the
  rail's budget), pads.

## Why it matters
Thermal relief makes hand soldering easier by narrowing the path from the pad to the plane. On an
inductor, FET, diode, fuse, connector or shunt that carries the rail, the spokes are the only
copper between the part and the pour, so the full current runs through two or four thin necks.
They heat, and the part's own heat cannot spread into the plane.

## Is it real?
- Judged only at RELIEF_MIN_A (3 A) or more, and only on a power entry whose source is not
  inferred.
- A pad that a track or via also joins counts as solid: the spokes are not its only path.
- Capacitor pads (ripple, see cap_ripple) and a logic IC's single supply pad are not judged.
- The spokes are measured where the fill crosses the relief gap, so the zone must be filled. An
  unfilled zone is refilled when the board loads.

## Fix
1. Set the pad's zone connection to solid: in the footprint's pad properties, or as a zone
   override on the carrying parts. This is the usual fix on a power part.
2. If relief is needed for assembly (a large THT pad on a thick plane), widen the spokes (the
   zone's thermal spoke width) or add spokes until spoke_mm passes required_mm.
3. Refill the zones and save before re-running.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `relief_on_power_pads`, `carrying_refs`, `_pad_connect`
