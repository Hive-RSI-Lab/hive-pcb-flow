# creepage_return_negative

A net declared below 0 V in constraints.json `voltages` is a return: its name reads as a ground
or return (GND, RTN, -48V_RTN, ...), or it joins one at DC through a 0 ohm resistor, inductor,
ferrite bead, fuse, net tie or a bridged jumper.

- Emitted by: scripts/check_creepage.py (`negative_returns`, #1585)   Gate: verify (P8)
- Severity: warning. Fixer domain: review - the fix is the constraints entry.
- Fields on the violation: net, voltage, joined_to (the return net), via (the parts on the path,
  empty when the name itself is the return), refs, msg.

## Why it matters
Every spacing is worked out from the difference between declared voltages. A return declared at
-48 V puts 48 V between it and every 0 V net on the board, and 96 V against the +48 V side it
returns. The check then asks for clearances the board does not need and misses the real pairs:
the return is the 0 V of its own supply.

## Is it real?
- A -48 V telecom supply whose positive side is grounded is the usual case: the rail is -48V,
  its return is 0 V. Declare the rail at -48 and the return at 0.
- VSS* names are not flagged: on a split supply VSS is a real negative rail. A net not on the
  board is not judged.
- A jumper counts as a link only when its footprint or value says bridged or closed; "NC" on a
  jumper is not read as closed (it as often means not connected).
- A link part that is not a DC short (a 0 ohm footprint fitted with a resistor, a fuse that is
  open by design) is a false alarm: say so in the report.

## Fix
1. Set the return's `voltage` to 0 (or remove it), and declare the rail at its true figure.
2. Re-run check_creepage and rules_gen: the clearances and DRC rules follow.
3. constraints.json is not a fixer's to edit - put the change in OPEN.

## Verify
```
bin/pcb-flow check_creepage --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1585
- check_creepage.py `negative_returns`, `_dc_links`
