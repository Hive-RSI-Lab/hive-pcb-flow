## 2026-12-21 [converter][cot][power] A COT buck with an all-ceramic output has no ripple at FB and nothing flagged it
Found working #1584 (item 3 of 3), 2026-12-21. A constant on-time
(ripple-mode) regulator switches on the ripple it sees at its FB pin. The
LM5017 datasheet (SNVS783K p. 10) asks for at least 25 mV there; with
ceramic output caps a few mOhm of ESR gives a fraction of a millivolt
after the feedback divider, so the part needs series R with the output
cap, a cap across the top resistor, or an RC from the switch node. A
board with plain ceramics on a COT part has the right nets and DC levels
and a clean ERC, and nothing flagged it.

Now a converter_limits.yaml row can say control: cot with
fb_ripple_min_mv, and check_converter errors converter_fb_ripple_low when
FB has no capacitor to a net other than ground (no injection network) and
dI x the output bank's ESR / the divider's lowest Vout/Vfb is below that
minimum. ESR is read from constraints ldo_caps esr_ohm, else a ceramic's
class default by capacitance, plus any series R; branches are in
parallel, so a ceramic straight across a Type 1 RC still errors. A
non-ceramic with no stated ESR is not judged and says so; an injection
network found is recorded, not judged.

Lesson: the ripple a COT part needs is the in-phase (resistive) part at
FB, after the divider; a big output bank does not supply it, and a
ceramic added across the ESR resistor takes it away.

Triage: now L2 | target L2 | owner scripts/check_converter.py | status done | note tests/test_check_converter.py (two ceramics error; 1 ohm Type 1 passes, a ceramic across it errors; a cap across Rtop is recorded; unverified row held; a non-COT part not judged)
