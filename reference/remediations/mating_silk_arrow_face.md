# mating_silk_arrow_face

A side-entry screw terminal whose footprint prints wire-entry arrows (filled
silk polygons) on a face other than its mouth. The copper and the mating
check can be right and the board still gets wired from the wrong side,
because the arrows are what the person holding the wire reads. Warning
severity: it does not fail a gate.

- Emitted by: scripts/lib/matinglib.py, through place_metrics.py (family
  `mating`) and check_mating.py, only for families marked
  `entry_arrows: true` in reference/connector_mating.yaml.
- Fixer domain: library. Scripts: lib_pull.py, fp_verify.py.
- Fields: `connector` (ref), `arrow_face_local` (the face the arrows sit
  on, footprint frame), `mouth_local` (the mouth face, footprint frame),
  `mouth` (the mouth in the board frame), `mouth_from` (what set the mouth:
  the yaml override, the extraction or the pad rule).

## Is it real?
- Check the mouth first, on the vendor drawing: the openings are on one
  face and the other is a solid wall. If the mouth is wrong (the yaml
  `mouth` override or the pad rule), fix that and the warning may go.
- Only filled silk polygons that point along the normal of the face they
  sit on are counted; a pin-1 triangle pointing sideways is not an arrow.

## Fix ladder
1. Arrows on the wrong face (WJ500V-5.08: the library prints them on the
   solid -y wall, the openings are on +y): mirror the arrow polygons onto
   the mouth face in the library footprint so they still point inward,
   re-pull it onto the board with lib_pull.py, run fp_verify.py.
2. The mouth was wrong instead: fix the yaml override or the extraction,
   then re-run the place gate; if the part was placed facing the wrong
   edge, flag `requires_pipeline_rewind`.

## Do not
- Rotate the placed part to match the arrows: the arrows are the fault,
  and turning it puts the solid wall at the board edge.
- Trust a render to settle it: the 3D model does not show which face has
  the openings.

## Verify
- `scripts/check_mating.py --pcb <board>`: no mating_silk_arrow_face, and
  the connector's fact shows `silk_arrows.face_local` equal to its mouth.

## Sources
- pcb-flow issue #1591 (bb-adc J1, WJ500V, shipped turned round).
- scripts/lib/matinglib.py - arrow_tip, arrow_face
