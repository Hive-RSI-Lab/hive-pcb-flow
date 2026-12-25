## 2026-12-25 [parts][step] The model check asked for a good model to be moved
A TO-263 sat right on its pads, and `check_model_fit` asked for a 4.2 mm
slide: it read the tab's custom pad as its 0.005 mm anchor, and the tab laid
over the two lead pads then scored higher. Two disc parts looked half as wide
as they are, because `step_refit.py` skipped a circle that OpenCASCADE writes
inside a SURFACE_CURVE. Both fixes were ready to be written into good boards.

Lesson: draw the part on its pads and look before you apply a check's fix. A
custom pad's size is its anchor's, never its copper's.
Triage: now L2 | target L2 | owner scripts/check_model_fit.py | status done | note custom pads by their drawn shape, no move that takes leads off copper, wrapped circles read; tests/test_model_fit.py, tests/test_step_refit.py
