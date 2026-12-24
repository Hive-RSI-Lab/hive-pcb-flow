# debug_vtref_open

The supply pin of an SWD debug header (VTref on a 10-pin Cortex header, VCC on a TC2030) is unwired, or
its net reaches nothing that supplies it. An error (#1626): the probe reads the target's logic level on
that pin, and most probes then report no target voltage and won't connect.

- Emitted by: scripts/check_pinouts.py (kind="debug_vtref_open", error, one per header; the rules are in
  scripts/lib/debug_vtref.py)   Gate: verify (P8, via verify_all.py).
- Fields: refs (the header, the MCU), net (none when the pin is open), pin, standard (the pinout row),
  want (the rails that power the MCU's debug pins).
- Read from the netlist. The MCU is the one IC whose SWDIO and SWCLK pins the header reaches.

## Is it real?
Nearly always. A header kept only for a probe that supplies the target itself still needs the pin wired:
that is the pin it supplies through.

## Fix ladder (cheapest first)
1. Wire the pin to the rail in `want`, straight or through a resistor of 1 k or less, a bead or a jumper.
2. The pin is wired through a larger resistor: lower it. The probe loads the pin, so its reading sags.
3. The header is not an SWD header at all: name the connector's real pinout in constraints.json
   `pinouts`.

## Do not
- Do not tie the pin to a spare GPIO or to another connector's supply.
- Do not wire it to the input supply to get a voltage there: see debug_vtref_rail.

## Verify
```
bin/pcb-flow check_pinouts --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
```
