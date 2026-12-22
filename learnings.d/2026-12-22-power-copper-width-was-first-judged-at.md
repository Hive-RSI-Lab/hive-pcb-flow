## 2026-12-22 [placement][routing][power] Power copper width was first judged at the end

Found working #1874, 2026-12-22. A motor drive board reached P8 with 52 check_current errors on its bus and phases. Nothing before P8 had asked whether power copper that wide fits between the parts, and rework that late moved the count from 61 to 59.

Now the place gate works out the room left for each power path at its IPC-2152 width and fails when no layer has it, naming the placement.corridors entry to add. The new power_route gate runs check_current and check_power_path as soon as the power nets are laid, and says for each finding whether a part has to move or the copper has to be redrawn.

Lesson: a check that needs only the parts or only the power nets belongs right after them; at the end it can only report what is too late to change.

Triage: now L2 | target L2 | owner scripts/power_width.py | status done | note tests/test_power_corridor.py
