## 2026-12-21 [check_body_clash][mechanical][enclosure] No check held the parts' 3D bodies to the lid's height
Found working #1622, 2026-12-21. check_model_fit compares a stated mount
height only, and check_body_clash judged bodies against each other, the
outline and the holes. Nothing compared a part's height with the lid above
it or its pin tails with the shim below it.

Now constraints mechanical.height_limits states each limit (side, max_mm, an
optional rect, why), and check_body_clash errors body_over_height for each
part whose placed 3D body passes it. A rect sets its own limit inside it, so a
pocket in the lid or a lower shim can be stated. The report lists each limit's
tallest part and margin, and the parts with no model, which it can't judge.
On blinky2 an 8 mm lid catches both 2.54 mm pin headers, which stand 8.54 mm.

Lesson: state the lid, shim or heatsink height in constraints as soon as the
enclosure is known; a part with no 3D model is not cleared by this check, so
read its height from the datasheet.

Triage: now L2 | target L2 | owner scripts/check_body_clash.py | status done | note tests/test_body_clash.py (a part over the lid errors, a zone replaces the side's limit); golden mutant body-over-height
