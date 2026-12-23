# mate_reverse_hazard

A single-row unkeyed connector whose plug, turned round, puts a rail on ground, ties two rails, or puts
a supply on a driven output. One warning per connector, listing every pin pair.

- Emitted by: scripts/check_mate_pins.py (`plug_hazards`, #1590)   Gate: verify (P8)
- Severity: warning. Fixer domain: schematic (a keyed part or a reordered pinout).
- Fields on the violation: pos (the first pair's pin), net, refs (the connector), connector, pairs
  [[pin, pin], ...] (pin k against pin n+1-k). Every connector judged is in the report's plug_hazards fact
  {ref, pins, shift, reverse, noted}.

## Why it matters
A bare 2.54 mm header with a Dupont or jumper-wire housing has nothing that stops the plug going on
turned round. That is the commonest bench mistake there is. If doing so meets +5V with GND, the supply or
the cable burns; if it meets a rail with SWCLK or TX, the pin driver of the probe or the MCU is
lost. The netlist is fine and every DRC passes: only the pinout's order decides it.
On a two-pin power input, turned round is reverse polarity: the board's ground takes the rail.

## Is it real?
- Judged on a connector with a J, P, CN, CON or X ref whose footprint family in
  reference/connector_pinmap.yaml is keyed: false and not wired, with one row of pads. A
  connector already in a stack or flip `mating_pairs` entry (and its mate on this board) is not
  judged: the mate fixes its orientation.
- Harm: a rail against ground, two different rails, or a supply (ground included) against a
  driven output: SWD and JTAG pins, UART TX, SPI out and clock by name, or a pad with pintype
  output.
- The mating housing may be polarized (a KK or Micro-Fit housing on a footprint the pinmap
  calls a bare header), or the board may survive it (a series diode, a polyfuse and a clamp).
  Then say so in constraints `plug_notes`: it quiets this way only, and the note goes in the
  report.

## Fix
1. Use a keyed connector (a shrouded header, JST-XH or PH, Molex KK with a polarized housing).
2. Or reorder the pins so the turned round plug meets nothing harmful: put GND in the middle, or
   between the rail and the signals, so no pin k against pin n+1-k pair is a rail and ground.
3. Or add protection (a series Schottky or an ideal diode on the input) and state it:
   `"plug_notes": [{"ref": "J1", "reverse": "series Schottky D1 blocks it"}]`.
   The shift way is judged on its own.

## Verify
```
bin/pcb-flow check_mate_pins --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1590
- check_mate_pins.py `plug_hazards`, `hazard`, DRIVE_RE
- reference/connector_pinmap.yaml (keyed, wired)
