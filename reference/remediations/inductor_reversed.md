# inductor_reversed

A chip needs its power coil one way round, and the silkscreen marks the wrong end of it. An error, one per
coil. Whoever builds or inspects the board lines the coil's own dot up with the printed one, and puts the
coil in back to front.

- Emitted by: scripts/check_inductor_polarity.py (kind="inductor_reversed"). Gate: verify (P8, via
  verify_all.py). Fixer domain: silk.
- Fields: refs (the coil, then the chip), pin (the chip's switching pin), mark_pad (the pad the mark
  belongs at), shown_pad (the pad the silkscreen marks), part (the coil the datasheet names).
- The rule is a row in reference/polarized_inductors.yaml, with the datasheet page it was copied from.
- A mark is a dot, a small shape, a cut corner, or a bar nearer one end. It may be in the coil's footprint
  or drawn on the board beside it. Marks that mirror each other at both ends cancel out.

## Why it matters
The chip is laid out for the field of a coil wound one way. The RP2350 datasheet says "the inductor has to
be the right way around to make sure the regulator operates properly" (6.3.8.3, p. 413). The netlist is the
same either way, so KiCad's rule check passes.

## Is it real?
1. Find the net on `mark_pad`. For an RP2350 it is the regulator's output (the 1.1 V supply), and the other
   pad is on VREG_LX.
2. Open the page in the row's `cite` and look at the figure. If the row is wrong, fix the row and quote the
   page.

## Fix ladder (cheapest first)
1. Move the mark in the coil's footprint to the end at `mark_pad`, on the board and in the library copy.
2. If the footprint has to stay as it is, swap the coil's two nets in the schematic, update the board, and
   turn the footprint by 180 degrees. The marked pad is then on the right net and the copper stays put.

## Do not
- Do not only turn the footprint. The mark turns with its pads, so the finding stays.
- Do not waive it because the board's other coils work either way.
- Do not judge the placement file by this check. `dfm_check` turns the part by the same table, and says
  `cpl_rotation` when the file is wrong.

## Verify
```
bin/pcb-flow check_inductor_polarity --pcb <ws>/kicad/<board>.kicad_pcb
```
