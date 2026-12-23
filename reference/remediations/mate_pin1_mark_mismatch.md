# mate_pin1_mark_mismatch

A stacked or flipped connector pair where the pad nearest this connector's silk pin-1 mark meets a
pad on the mate other than the mate's position 1. One error per pair.

- Emitted by: scripts/check_mate_pins.py (`pin1_violation`, #1590)   Gate: verify (P8)
- Severity: error. Fixer domain: library (the footprint's mark or numbering).
- Fields on the violation: pos (this connector's marked pad), net, refs (the connector), connector,
  mate, pin (the marked pad), mate_pin (the pad it meets), mate_pos1. The pair's fact in the report
  carries pin1 {mark_pad, meets, mate_pos1, mate_pos1_from: mark | pad 1}.

## Why it matters
The nets can all agree (mate_pin_mismatch is quiet) and the boards still go together wrong: at
assembly, and in the field, people line up the silk marks, not the netlist. A pin-1 dot drawn at the
far end of a header, or a footprint renumbered without moving its mark, tells the assembler to turn
the daughter board round. On a keyed pair that bends pins; on an unkeyed one it powers the board
backwards.

## Is it real?
- Judged only on a `mating_pairs` entry with mount stack or flip (a cable pair is not: the cable
  sets which pin meets which).
- The mark is a silk dot (radius 0.5 mm or less), a small filled poly (1 mm span or less) or a
  free L-corner (two perpendicular lines of 2 mm or less meeting where no other silk line does,
  the KiCad PinHeader and PinSocket mark). Its pad is the one it is clearly nearest: under 0.7 of
  the next pad's distance. No mark, or marks nearest different pads: not judged.
- The mate's position 1 is the pad nearest its own mark, else its pad 1 (mate_pos1_from says
  which). A mate whose mark is honestly elsewhere by design needs its silk fixed too.

## Fix
1. If the netlist is right and the mark is wrong: move the mark in the footprint to the pad that
   meets the mate's position 1 (mate_pos1), and update the library copy.
2. If the mark is right and the numbering is wrong: renumber the footprint's pads, then check
   mate_pin_mismatch stays quiet.
3. Re-run the check on both boards of the pair.

## Verify
```
bin/pcb-flow check_mate_pins --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1590
- check_mate_pins.py `pin1_violation`, `mark_pad`, `_silk_marks`
