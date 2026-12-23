# entry_wire_undersized

A rail with no connector enters the board through plated test-point or wire pads, and the thickest
wire those holes take carries less than the rail's current.

- Emitted by: scripts/check_current.py (`entry_wire_undersized`, #1586)   Gate: verify (P8)
- Severity: error. Fixer domain: parts (the entry pad or a connector).
- Fields on the violation: pos, net, refs, wire_a (what the wires carry together), current_a,
  entry_pads (each pad's drill_mm, the AWG it takes and that wire's amps).

## Why it matters
The wire soldered into the pad is the rail's entry. A 0.8 mm hole takes 22 AWG at most, rated for
about 7 A in chassis wiring; a rail that draws more heats the wire and the joint. No layout check
sees this because the copper on the board can be wide enough.

## Is it real?
- The wire a hole takes is the thickest in reference/wire_ampacity.yaml (PowerStream chassis
  wiring) whose diameter plus 0.15 mm (IPC-2222 level C) fits the drill.
- A rail with a connector on it, or that an on-board part (inductor, transistor, diode,
  transformer) sources, is skipped.
- Not judged on a power entry whose source is inferred.

## Fix
1. Put a connector rated for the current on the rail.
2. Or drill the entry pads for a thicker wire (the table gives the hole each AWG needs), or add
   parallel entry pads.
3. If the wire is bundled or runs hot, derate below the chassis figure.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `entry_wire_undersized`, `wire_rows`; reference/wire_ampacity.yaml
