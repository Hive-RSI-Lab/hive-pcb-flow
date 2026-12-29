## 2026-12-29 [pcb][power] The frequency resistor lookup ignored the pin table

Found on PCB-0007-A and PCB-0008-B. Their board files carry no pin names, so
check_converter skipped both bucks: it couldn't find the resistor that sets the
switching frequency. The pin table (reference/part_pinouts.yaml) already had
the AP64350, but the lookup read names from the board file only.
Now it takes them from the table when the board has none. The LM5017 and
TPS54360 got a row there, and the AP64350 and TPS54360 got current limits.
On PCB-0022-A the check now warns that L1 saturates at 1.6 A, under the
TPS54360's 5.5 A typical switch limit. PCB-0018-A's LM5164 is now read from its
own resistor too: 395.6 kHz where the board data declares 400.
Run on 26 boards, only these four changed.
Lesson: when a lookup gains a fallback, give it to every place that asks the
same question.

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note tests/test_check_converter.py
