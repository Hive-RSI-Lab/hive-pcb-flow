## 2026-12-16 [esd][check] A pull-up to a clamped rail made an open cable line pass check_esd
Found on the fusion hts-coil coil-driver board, P8 verify.
The arm-loop input /LOOP_IN leaves the board at J608 with a 10k pull-up to
+3V3 and no clamp of its own. Once esd.clamps listed a BAV99 (D604, fan
tach) whose rail leg sits on +3V3, check_esd reported /LOOP_IN as clamped
"behind series part R549": the one-series-part search took the pull-up for
the line going on and found D604's rail pin on the far side. The real
error disappeared from the report; the board would have shipped with the
operator-touched lid switch line unclamped.

Now a resistor from a non-rail line to a rail (POWER_RE) is a pull-up, not
a series part, and a clamp pin beyond it does not count. A resistor in
line between two signal nets, and a fuse or diode into a rail, are judged
as before.

Lesson: listing a multi-pin clamp by ref makes every pin of it a clamp
pin. Any search that walks one part away from the line has to ask whether
the far net is still the line.

Triage: now L2 | target L2 | owner scripts/check_esd.py | status done | note tests/test_check_esd.py (pull-up to a clamped rail is no clamp)
