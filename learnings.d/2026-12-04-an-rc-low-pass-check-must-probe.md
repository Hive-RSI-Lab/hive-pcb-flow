## 2026-12-04 [bench][e2e][spice][rc_lowpass] An RC low-pass check must probe the filter's own output, and must not assume where the bias sits
Found checking D6 (#1696) against main on the ntc_front E2E brief, branch a972f/lowpass-low-side, 2026-12-04.
Both boards had the same filter: 15k in series, 4.7u to GND, output at
/NTC_OUT. Main scored spice:lowpass 1.0 and D6 scored 0, with "no R path
+3V3 -> /NTC_DIV with a shunt C to GND". Two faults in the check, not in
the boards. First, the sense pattern matched /NTC_DIV and /NTC_OUT, and the
check took the first sorted match, so it probed the divider node in front
of the series R. On main that gave 2.3-2.9 Hz, a number with no physical
meaning. Second, the check drove `in` (+3V3) and needed a resistor path
from it. D6 put the 10k bias on the low side, with the NTC from +3V3. The
NTC is off-board and open in the deck, so nothing joined +3V3 to the
network, and a working filter scored 0.

The fix (scripts/lib/e2elib.py rc_nets) probes the first match with a
shunt C to gnd. When `in` reaches no resistor path to the output, it
drives the net that a connector pin joins to `in` (the sensor node) as an
ideal source. Main now reads 1.23-1.53 Hz (25k into 4.7u) and D6 reads
2.04-2.54 Hz (15k into 4.7u), both inside the brief's 0.5-5 Hz window.

Where else it applies: a hidden check that resolves a net by pattern should
pick the net by its role (shunt C, series R), not by sort order. An
off-board part on either side of a bias network is a design choice, and the
deck must not score one side only.

Triage: now L2 | target L2 | owner scripts/lib/e2elib.py | status done | note rc_nets in check_spice; tests in tests/test_bench_e2e.py (both bias sides, probe choice)
