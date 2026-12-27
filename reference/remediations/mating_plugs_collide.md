# mating_plugs_collide

Two connectors sit side by side at one board edge with their mouths facing
the same way, and the space between their middles is less than two plugs
take. Each plug goes in alone, but the second one meets the first. Warning
severity: it does not fail a gate, but it counts in the placement score.

- Emitted by: scripts/lib/matinglib.py, through place_metrics.py (family
  `mating`) and check_mating.py, only between families with a `plug_w_mm`
  in reference/connector_mating.yaml (barrel_jack).
- Fixer domain: placement. Scripts: place_edit.py, render.py.
- Fields: `connector` and `other` (refs), `mouth` (+x/-x/+y/-y, board
  frame, y down), `pitch_mm` (middle to middle across the way in),
  `need_mm` (half of each family's plug width, added up).

## Is it real?
- `plug_w_mm` is a fat plug. A board whose brief names a slim one has room
  at less: Same Sky's PP3-002A is 8.2 mm across.
- Two jacks that never have a plug at the same time (one or the other
  powers the board) can stay. Say so in the brief.
- The plug is taken to sit on the middle of the courtyard. Two different
  jacks whose courtyards are lopsided can read up to about 1 mm off.

## Fix ladder
1. Move the two apart along the edge until `pitch_mm` reaches `need_mm`.
2. No room on that edge: put one of them on another edge.
3. Neither: name the plugs in the brief and check their drawings against
   `pitch_mm`.

## Do not
- Lower `plug_w_mm` for one board: the width is the plug's, not the board's.

## Verify
- `scripts/check_mating.py --pcb <board>`: no mating_plugs_collide.

## Sources
- Switchcraft 760, 762 and S760, 0.56 in (14.2 mm) across:
  https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/8888/ca_____07984_cd.pdf
- Same Sky PP3-002A, 8.2 mm across:
  https://www.sameskydevices.com/product/resource/pp3-002a.pdf
- docs/failure-modes.yaml MECH-03.
