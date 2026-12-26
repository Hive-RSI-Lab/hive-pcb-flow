# reversed_input_damage

A two-wire power connector can be plugged in, or wired, the wrong way round, and
nothing stops the reversed volts before they reach the parts named: an IC pin goes
below its datasheet's absolute minimum, or a polarised capacitor is reverse biased.
Electrolytic, tantalum and polymer parts can vent or short (#1595). The diodes on
the board are judged by `rating_reverse_polarity`.

- Emitted by: scripts/check_ratings.py (kind="reversed_input_damage")   Gate: verify
  (P8, via verify_all.py); runs from P4 on.
- Fixer domain: schematic (cluster_violations.py).
- Fields: ref (the connector), net (its rail), parts [the harmed refdes], net_v (the
  reversed volts), scenario. Warning, one per connector.

## Is it real?
- `reversed_inputs` in the report lists every two-wire power connector with what was
  found: `harmed`, `not_judged` (ICs whose extraction gives no minimum, or whose
  ground is not tied to the connector's), `made_by` (an output of this board, not
  judged) or `held_by` (a fuse ahead of a clamp).
- The rail is followed through fuses, beads, net ties and closed jumpers, and stops at
  a diode, a FET or an IC. Those are taken to block; a FET fitted the wrong way round
  is not caught here.
- A connector on a rail made elsewhere on the board through a part with no pin names
  can look like an input. Check what feeds the rail.

## Fix ladder (cheapest first)
1. A series Schottky, where its drop and heat are acceptable.
2. A P-FET (or an ideal-diode controller) in the positive wire.
3. A fuse, then a unidirectional TVS or diode to ground behind it: it conducts on a
   reversed plug and the fuse blows. Size the diode for the fuse's melting energy.
4. A connector that cannot be plugged in reversed. The wires can still be crimped the
   wrong way, so mark + and - at the pads.

If the plug is keyed or the board is a bench tool, a waiver is fair. Name the harmed
parts and mark + and - at the connector; this check does not look for that mark.

## Do not
- Do not call an electrolytic non-polarised in parts.json to silence it.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
```

## Sources
- scripts/check_ratings.py docstring; hive-pcb-flow issue #1595.
