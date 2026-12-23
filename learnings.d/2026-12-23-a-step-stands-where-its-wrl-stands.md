## 2026-12-23 [parts][step] A STEP stands where its WRL stands
A footprint names the .wrl and its (offset)/(rotate) are fitted to it, but the
STEP export swaps in the .step of the same name, and EasyEDA gives the two
files different origins. Of 59 parts in three boards' libraries, 31 STEPs
stood more than 0.05 mm away (KiCad's own export measured it): a TO-252 5.1 mm,
an ESP32 module 3.8 mm, 1210 capacitors 1.25 mm into the board. The render
looked right; the enclosure is fitted to the STEP. The boxes agree in size
within 0.1 mm once the arcs' true extremes are in them, so the box alone gives
the shift. The vertices can't: many STEPs hold solids the WRL leaves out.

Lesson: when a part has a .wrl and a .step, compare where they stand whenever
either is pulled, and move the STEP. Leave the placement listed in its
*SHAPE_REPRESENTATION alone: the reader applies it on top of the body.
Triage: now L2 | target L2 | owner scripts/step_refit.py | status done | note tests/test_step_refit.py (each quarter turn, metre units, the placement left alone, lib_pull and board wiring); mutant model-step-off
