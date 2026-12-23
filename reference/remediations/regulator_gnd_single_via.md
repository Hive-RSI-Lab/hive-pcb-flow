# regulator_gnd_single_via

A regulator's ground pad, or its output capacitor's, reaches ground through exactly one via or
plated hole, and its copper holds no ground pour on its layer. One warning per pad copper island.

- Emitted by: scripts/check_current.py (`regulator_gnd_single_via`, #1586)   Gate: verify (P8)
- Severity: warning. Fixer domain: router.
- Fields on the violation: pos, layer, net (the ground net), refs, regulator, pads (the ground
  pads on that copper).

## Why it matters
The regulator's whole return current, its switching edges included, runs through one via barrel.
The barrel's inductance sits in the hot loop, so ground bounces at the switching frequency, and
one via may also be too small for the DC current.

## Is it real?
- A regulator is a U or IC part with a pin named as an output (OUT, VOUT, VO) or a switch pin;
  its output capacitors are the two-pad capacitors on its output nets (past the inductor, for a
  buck). Judged whatever the current.
- Copper that already holds a ground pour on its layer is not judged: the pour is the return.

## Fix
1. Add vias beside the ground pad (thermal pad vias on an exposed pad), as close to the pad as
   the land pattern allows.
2. Or pour ground on that layer under the regulator and its capacitors.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `regulator_ground_vias`
