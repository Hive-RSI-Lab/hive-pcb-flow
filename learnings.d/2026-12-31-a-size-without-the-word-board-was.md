## 2026-12-31 [brief] A size without the word board was let go
A brief said "100 x 30 mm, corners rounded at 4 mm radius, 2 layers, 1.6 mm
FR4". A copy of the board made 101 mm wide passed `brief_fact_off`, with only a
note for the reviewer. The size had no name beside it, so `check_brief` didn't
trust that it was the board's, though it trusted the layers and the corners in
the same line.

Now a size that opens such a line is the board's. "Sensor head 80 x 50 mm, 2
layers" and a lone "80 x 50 mm" still fail nothing. 206 other briefs read the
same as before.

The gap showed only when our test got the brief word for word. Its short copy
said "Board 100 x 30 mm". The fault still counted as caught, by a weak warning
about a pour, so the count alone hid it.

Lesson: after a rerun, compare which check catches each fault, not only how many
are caught.

Triage: now L2 | target L2 | owner scripts/check_brief.py | status done | note tests/test_check_brief.py
