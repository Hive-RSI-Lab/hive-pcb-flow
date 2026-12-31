## 2026-12-31 [checks] Swapped supply names by a screw terminal passed
A fault was planted on a finished power board: "+12V" and "-12V" traded places
beside J3, a two-way screw terminal. check_silk said nothing, for two reasons.

- It read a one-word label only within 1.5 mm of a pad. A terminal's body is in
  the way there, so its labels stand 4 mm off.
- It gave each label to the part with the nearest pad. That was a light's
  resistor, not the terminal.

Now supply and ground names in a line along a connector's pins are read up to
5 mm away, and resistors and capacitors don't take them. On 188 board files, 24
have such labels: none got a new warning, and swapping any two different names
on them was caught every time (43 of 43).

Lesson: the first test board had only the connector on it and passed. The real
board still failed, because of the parts around it. Copy the neighbours into the
test too.

Triage: now L2 | target L2 | owner scripts/check_silk.py | status done | note tests/test_silk_labels.py
