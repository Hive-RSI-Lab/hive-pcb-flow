## 2026-12-29 [pcb][power] A declared bootstrap net was read as a second input

Found on PCB-0018-A. Its constraints declare 50 V on U201's bootstrap net
(LM5164, BST pin). check_converter looks for the one rail above the output to
call the input, found two, and skipped the converter. Declaring one more net
took a check away.
Now a net that holds only the IC and capacitors to its switch node is left
out. A second rail with a capacitor to ground, or with anything else on it,
still stops the read. The LM5164, SCT2A25, TPS563201 and TPS61040 got rows in
reference/converter_limits.yaml in the same change. SCT2A25's row found
PCB-0004-A's L20 at 3.6 A Isat under the part's 4 A typical limit.
Run on every board with a layout, only these two changed.
Lesson: when a check says it can't read a converter, look at what it counted
before you add data to the board.

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note tests/test_check_converter.py
