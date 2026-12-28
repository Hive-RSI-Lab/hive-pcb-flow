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
- Check the mouth first. Both faces can have openings, so measure how far
  a thin wire (0.6 mm) gets in at the pin, in the 3D model or on a section
  in the vendor drawing: 3 mm or more from the entry face, under 1 mm from
  the back. A 1.2 mm wire stops after 1 mm at the true entry of some. If
  the mouth is wrong (the yaml `mouth` override or the pad rule), fix that
  and the warning may go. This has happened: the WJ500V-5.08 row said +y
  for a while and the arrows, on -y, were right (#2044).
- Only filled silk polygons that point along the normal of the face they
  sit on are counted; a pin-1 triangle pointing sideways is not an arrow.

## Fix ladder
1. Arrows on the wrong face: mirror the arrow polygons onto
   the mouth face in the library footprint so they still point inward,
   re-pull it onto the board with lib_pull.py, run fp_verify.py.
2. The mouth was wrong instead: fix the yaml override or the extraction,
   then re-run the place gate; if the part was placed facing the wrong
   edge, flag `requires_pipeline_rewind`.

## Do not
- Rotate the placed part to match the arrows before the mouth is proved:
  if the arrows are the fault, turning it puts the back at the board edge.
- Trust a render to settle it: a window into the clamp looks like a wire
  entry from outside. Measure the depth.

## Verify
- `scripts/check_mating.py --pcb <board>`: no mating_silk_arrow_face, and
  the connector's fact shows `silk_arrows.face_local` equal to its mouth.

## Sources
- pcb-flow issues #1591 (the check) and #2044 (its first example was the
  mouth row's fault, not the footprint's).
- scripts/lib/matinglib.py - arrow_tip, arrow_face
