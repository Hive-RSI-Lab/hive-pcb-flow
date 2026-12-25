## 2026-12-24 [checks][values] A space in a value made 100 nF read as 100 uF

`parse_value` read only the first word of a value, so "100 nF" was 100 and
"10 k" was 10. For a capacitor `part_value` then took the bare number as uF and
gave 100 uF. Every check that reads values goes through these two, and none
said it could not read one. Over 18149 values in real netlists, schematics and
parts files, 73 now read differently and each one we read is right now.

A lone "m" after a space is still left alone ("2 m" may be two metres), and a K
or M after a capacitor's bare number is its tolerance ("0.1 K X7R").

Lesson: a reader that drops the rest of the text must first look at whether
the next word is the unit.

Triage: now L2 | target L2 | owner eng/units.py, scripts/lib/engcalc.py | status done | note tests/test_engcalc_rf.py holds each spelling
