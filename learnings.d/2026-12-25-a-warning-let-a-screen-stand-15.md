## 2026-12-25 [parts][step] A warning let a screen stand 15 mm off its pins
`model_step_off` was a warning, and the libraries of older boards were pulled
before `step_refit.py` existed. A phone board's OLED stood 14.98 mm from its
pins in the 3D viewer, and a network switch's five Ethernet jacks 5.8 mm
behind their holes. Both boards had passed every gate, and the person found
the screen. KiCad's own render reads the .wrl, so its pictures looked right.

Lesson: when a check can prove a part is drawn in the wrong place and one
command repairs it, the finding is an error. Judge a 3D model in the file the
viewer draws, not in the KiCad render.
Triage: now L2 | target L2 | owner scripts/check_model_fit.py | status done | note model_step_off is an error for the same body elsewhere, a warning for another body; tests/test_step_refit.py; mutant model-step-off
