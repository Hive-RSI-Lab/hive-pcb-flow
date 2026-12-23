# mating_mouth_recessed

A USB connector (USB-C, micro or mini USB) that faces its nearest board
edge and sits within the inset limit (`mouth_tol_mm`, the error), but more
than `mouth_warn_mm` (0.2 mm) inside it. A USB plug's overmould sits close
behind its metal shell, so a receptacle set back even 0.4-0.5 mm can stop
the plug before it seats, against the board edge or the case wall in front
of it. Warning severity: it does not fail a gate, but it counts in the
placement score.

- Emitted by: scripts/lib/matinglib.py, through place_metrics.py (family
  `mating`) and check_mating.py, only for families with a `mouth_warn_mm`
  in reference/connector_mating.yaml (usb_c, usb_micro_mini).
- Fixer domain: placement. Scripts: place_edit.py, render.py.
- Fields: `connector` (ref), `mouth` and `nearest_edge` (+x/-x/+y/-y,
  board frame, y down), `gap_mm` (board between the courtyard front and
  the edge it faces).

## Is it real?
- What is measured is the courtyard front. A footprint whose courtyard
  stops short of the shell's front lip reads further in than the part
  sits: check the vendor drawing's front-to-pad distance against the
  courtyard before moving the part.
- A mid-mount or board-edge USB-C that sits in a cut-out: the gap is to
  the cut-out's edge, which is right.

## Fix ladder
1. Move the connector toward the edge it faces until `gap_mm` is 0.2 or
   less (at or over the edge is best); copper-to-edge still applies to its
   pads, and the shell's front lip may overhang the edge.
2. If the pads cannot come closer (copper-to-edge), extend the outline
   with a tab under the connector rather than leaving it set back.

## Do not
- Widen `mouth_warn_mm` for one board: the limit is the plug, not the
  board.

## Verify
- `scripts/check_mating.py --pcb <board>`: no mating_mouth_recessed, and
  the connector's fact shows `gap_mm` of 0.2 or less.

## Sources
- pcb-flow issue #1615 (a USB-C receptacle 0.46 mm inside the edge
  passed; pd-trigger's J1 sits 0.38 mm in).
- docs/failure-modes.yaml MECH-02.
