## 2026-12-27 [pcb][place] Three checks measured something simpler than the part
On our own redraw of a known-good board, nine findings were wrong, for one
reason: the check measured an easier shape than the one on the board.

- `check_fp_geometry` read a 1.5 x 0.9 mm slot as a 0.9 mm hole. It now reads
  both sides. A slot long enough for the stock hole's lead goes to
  `not_judged`, because only the drawing says if the lead is flat. A shorter
  slot still warns.
- `place_metrics` drew a square round a 6 mm round screw pad, and the square's
  corner crossed the board's rounded one. Round and oval pads are now drawn
  round against the outline and the keepouts.
- `check_mate_pins` looked for a terminal's label within 3 mm of its pads. The
  label is printed against the body, on the side the wires go in. It now looks
  round the body too, unless the same terminal elsewhere is nearer to the text.
  `SWITCH` counts as a label.

Old and new code gave the same findings on 24 finished boards and 6 boards by
others, so nothing real was lost there.

Lesson: when a check fires on a board that works, compare the shape it
measured with the shape in the file before you excuse the finding.

Triage: now L2 | target L2 | owner scripts/lib/placelib.py | status done | note tests/test_place.py, tests/test_fp_geometry.py, tests/test_mate_pins.py
