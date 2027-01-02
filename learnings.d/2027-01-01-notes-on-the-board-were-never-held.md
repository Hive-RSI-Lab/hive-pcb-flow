## 2027-01-01 [fab] Notes on the board were never held to its file
Four planted faults in words passed every check: a maker's note with another
thickness, copper and finish than the stackup, a hole distance 2 mm off, a 50
ohm line that the stack can't give, and "REV 3" on a revision 4 board.

`dfm_check` now has a `board_notes` family that reads the texts drawn on the
board and compares them with the file.

Three wrong warnings came up on the other boards before the tests were written.
"REV A" was held to a title block that says 1, which both are the first
revision. "S2 LINE 50mm" was read as a width, and it is a length. One board with
six prints of one revision got six findings.

Lesson: a word check needs the words of real boards. List them first, and write
down which ones it must stay quiet about.

Triage: now L2 | target L2 | owner scripts/dfm_check.py | status done | note tests/test_dfm_board_notes.py
