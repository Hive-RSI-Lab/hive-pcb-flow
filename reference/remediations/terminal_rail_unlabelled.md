# terminal_rail_unlabelled

Two or more screw terminals with the same footprint carry different rails, and this one has no
IN/OUT/SWITCH or rail-name silk text by it. One warning per unlabelled terminal.

- Emitted by: scripts/check_mate_pins.py (`terminal_warnings`, #1590)   Gate: verify (P8)
- Severity: warning. Fixer domain: silk (a label to add).
- Fields on the violation: pos (the terminal's centre), refs (the terminal and its twins),
  connector, twins, rails.

## Why it matters
mate_unkeyed_rail_swap catches two identical unkeyed headers: a plug made for one fits the other.
A screw terminal has no plug at all. Any stripped wire goes into any terminal, so two identical
blocks side by side, one +24V in and one +5V out, are told apart only by what the silk says. A
board without that label gets the supply wired into the output sooner or later.

## Is it real?
- Judged on footprints in a wired family of reference/connector_pinmap.yaml (screw-terminal:
  TerminalBlock, ScrewTerminal, KF/DG/WJ LCSC parts) with a J, P, CN, CON or X ref.
- Two terminals are twins when they share a footprint and some pin carries a different net on
  each where either net is a supply rail.
- Labelled: silk text (board gr_text or footprint text other than the reference) with a word IN,
  OUT, INPUT, OUTPUT, VIN, VOUT or SWITCH, or one of the terminal's rail names (12V for +12V). Its
  anchor is inside the box around the terminal's pads, grown by the largest pad's half-size plus
  3 mm, or within 3 mm of the terminal's courtyard with no twin nearer to it.
- Text on a fab layer, or hidden, does not count: the person with the screwdriver reads silk.

## Fix
1. Add silk text next to each terminal: "24V IN", "5V OUT", or the rail names by their pins.
2. Or use different terminals (a different pitch or pin count) so the wire harness cannot swap.
3. Re-run the check: a labelled terminal is quiet even if its twin is not.

## Verify
```
bin/pcb-flow check_mate_pins --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1590
- check_mate_pins.py `terminal_warnings`, `_labelled`, LABEL_WORDS
