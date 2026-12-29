# inductor_unmarked

A chip needs its power coil one way round, and nothing on the silkscreen says which way. An error, one per
coil. Whoever fits the coil by hand, or checks a finished board, has to guess.

- Emitted by: scripts/check_inductor_polarity.py (kind="inductor_unmarked"). Gate: verify (P8, via
  verify_all.py). Fixer domain: silk.
- Fields: refs (the coil, then the chip), pin (the chip's switching pin), mark_pad (the pad the mark
  belongs at), part (the coil the datasheet names). shown_pad is null.
- The rule is a row in reference/polarized_inductors.yaml, with the datasheet page it was copied from.
- Not a mark: an outline that is the same at both ends, a dot at each end, a dot halfway along, or anything
  printed on the other side of the board.

## Why it matters
See inductor_reversed.md. A plain coil footprint has no mark, because most coils don't need one.

## Is it real?
Check that the coil you picked has a mark on its body. This check doesn't look. If it has none, the part is
wrong too: pick one that has, such as the one in `part`.

## Fix
1. Print a dot in the coil's footprint, past the end at `mark_pad` and clear of the pad, on the board and
   in the library copy.
2. No room there: a bar along that end of the outline, or two cut corners at that end only.
3. Run `dfm_check` again before the order. If it says `cpl_coil_unchecked`, look at the coil in the maker's
   preview as well.

## Do not
- Do not draw the dot at pad 1 from habit. Read `mark_pad` in the finding.
- Do not draw it beside a neighbour. A mark drawn on the board that also sits by another part isn't read as
  the coil's, and the coil goes to `not_judged`.

## Verify
```
bin/pcb-flow check_inductor_polarity --pcb <ws>/kicad/<board>.kicad_pcb
```
