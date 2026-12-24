## 2026-12-21 [kicad-cli][drc][rules_gen] A clean DRC says nothing about a custom rule that never matches, and KiCad stops reporting a check at 199 hits
Found working #2003, 2026-12-21; measured on KiCad 10.0.6. A .kicad_dru
rule whose condition matches nothing on the board, or that a later rule
overrides (KiCad applies the last matching rule), passes DRC exactly like a
rule the board meets. Zero violations is only evidence for rules that can
fire.

kc.py drc-probe proves each rule on a scratch copy: it raises every rule's
min past the board (gaps by --gap-mm, sizes by 10 mm) and credits each DRC
hit to the rule its message names (`rule 'X' ...`). A rule with no hit gets
a rule_cannot_fire warning.

The trap in the probe itself: kicad-cli caps how many hits it reports per
check. track_width, via_diameter, annular_width, drill_out_of_range and
hole_to_hole each stopped at exactly 199, clearance at 499. With every rule
raised at once, one rule fills the cap and hides the rest. On kiln-ctrl one
run proved 9 of 53 rules; re-running with only the unproven rules raised
proved 36 of 53 in 6 runs (36 s). The probe re-runs until nothing new fires
or no check is at the cap.

A +1 mm gap is too small for a rule between nets that sit apart. On the
lumina carrier, HV_48V_to_HV_48V (+48V_SW to V48_RTN) got no hit at +1 mm
and 43 at +10 mm. So a gap rule still unproven gets one last run at +25 mm.
Two rules stayed dead even at +25 mm. magjack_isolation_barrier (1.3 mm)
and poe_tap_differential_pair (0.6 mm) both come before
hv_tap_general_clearance, which matches every pair they match, so KiCad
holds those pairs at 0.6 mm and the 1.3 mm barrier is never checked.

Triage: now L2 | target L2 | owner scripts/check_dru_probe.py | status done | note verify runs it (checks.d/check_dru_probe.yaml); planted fault dru-rule-dead; tests in tests/test_check_dru_probe.py and tests/test_kc_gate.py
