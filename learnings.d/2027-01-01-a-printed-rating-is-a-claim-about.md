## 2027-01-01 [silk] A printed rating is a claim about the board
Four planted faults passed every check: "CENTRE -" by a jack whose centre is the
supply, "FUSE 5A" by a 1.5 A fuse, "0.5A" at an input above 18 W of printed outputs,
and "AC/DC" at an input the brief gives as DC. `check_silk` measured where such
words stand and how big they are, and nothing read what they say.

`check_silk` now holds the centre sign, the fuse size and the input amps to the
nets, the part and the other print. `check_brief` holds AC and the output amps to
the brief. Over 469 boards neither speaks, but only about nine of them print amps.

Lesson: whoever wires, feeds or repairs a board goes by its print, so hold each
printed number to the part or net it speaks of.

Triage: now L2 | target L2 | owner scripts/lib/print_values.py | status done | note tests/test_print_values.py
