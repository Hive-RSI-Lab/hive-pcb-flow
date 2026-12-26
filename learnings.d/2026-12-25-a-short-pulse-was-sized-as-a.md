## 2026-12-25 [layout][check] A short pulse was sized as a steady current
A strobe light's LED bank draws at most 17 A for up to 25 ms, and its charger
holds the rms over a whole cycle to 5.3 A. check_current had one current per
rail and took it as steady, so it asked for about three times the copper the
board needed. The necks were right, but they could only pass on a waiver, and
stating 5.3 A instead would have hidden the peak from the voltage-drop check.

Lesson: give a rail that works in pulses its `pulse`: the peak, how long it
lasts, the rms over the fastest cycle, and where those figures come from. The
copper then has to pass two readings: steady heating at the rms, and one pulse
with no heat leaving the copper. Keep current_a at the peak.
Triage: now L1 | target L1 | owner scripts/check_current.py | status done | note power[].pulse, also on an override; rules_gen sizes the DRC width the same way; tests/test_current_pulse.py (#2093)
