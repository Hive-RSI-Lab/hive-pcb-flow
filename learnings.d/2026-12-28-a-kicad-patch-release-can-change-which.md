## 2026-12-28 [kicad-cli][teardrops][pin] A KiCad patch release can change which teardrops it makes, while every recorded baseline still passes
Found moving the pin from 10.0.6 to 10.0.9 (#2382). Every `kicad_recorded`
baseline kept its findings and scores, but
lib/teardroplib.py models KiCad's teardrop code, and that code changed in
10.0.7 (ae47c29e) and 10.0.8 (20cbfb7a). No baseline
showed it; the module's own docstring did, as three rules left to port.

Probed on tests/fixtures/teardrops/led_dropped.kicad_pcb with both versions:
a track through a via gets two drops (10.0.6: three); max_width 0 gives a
drop (10.0.6: none); a drop near another net's pad is narrowed, or left out
when even the track's own width does not clear (10.0.6: always whole).

A foreign track with no pad of its own takes the net of the pour it lies in
when KiCad loads the board, so a probe for clearance needs a pad on that net.

When the pin moves, diff the KiCad sources our code models (teardrop.cpp,
teardrop_utils.cpp), not only the baselines. The live tests are in
tests/test_teardrops.py (test_live_through_max_width_0_and_fit).

It also changed what a rule catches. 10.0.9 holds `disallow zone` to pours,
which 10.0.6 let by, and to rule areas, whose type is 'Zone' as well: the
connector keep-outs overlap one another, and four of the test's six were
reported. A condition that means pours only says
`(A.Type != 'Zone' || A.NetName != '')`, since a rule area has no net.

Triage: now L2 | target L2 | owner scripts/lib/teardroplib.py | status done | note the live tests skip on any KiCad but RECORDED_KICAD, so the next pin move runs them on the new one
