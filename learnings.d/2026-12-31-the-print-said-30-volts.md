## 2026-12-31 [checks] The print said 30 volts, the brief said 20
Three faults planted in a finished power board passed every check, though one
line of its brief each ruled them out:

- The input labels were changed from "15-20V IN" to "15-30V IN". No check read
  the volts in a label.
- The board file said 0.8 mm thick, and the brief 1.6 mm.
- The four 4 mm corners were drawn square.

check_brief already opened the line "100 x 30 mm, corners rounded at 4 mm
radius, 2 layers, 1.6 mm FR4" and took two of its four facts. It now takes all
four, and compares the input volts on the silk with the brief's range. geom also
skipped the radius of KiCad 10's rounded rectangle (`gr_rect` with `radius`) and
read such a board as square.

Lesson: when a check reads a line, list every fact on that line, and either judge
each one or say that it wasn't judged.

Triage: now L2 | target L2 | owner scripts/check_brief.py | status done | note tests/test_check_brief.py
