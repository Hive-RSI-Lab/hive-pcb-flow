## 2026-12-26 [pcb][silk] A courtyard is not the part

check_silk's new pin 1 rule asks whether the mark is under the connector once
it is fitted (#1599). Where a footprint has no Fab drawing it took the
courtyard for the body, and called seven marks hidden on hw-lab's boards. On
the two looked at in a picture (bldc-drive J5, lowpower-node J202) the dot is
in plain sight: the courtyard takes in the pads and the strip beside them. The
rule now judges only a body the Fab layer draws, and finds none of the seven.

Lesson: look at a new rule's first hits in a picture before trusting the
outline it measures against.

Triage: now L2 | target L2 | owner scripts/lib/silk_labels.py | status done | note tests/test_silk_words.py
