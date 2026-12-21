## 2026-12-21 [mech][3d-model][bom] A 3D model of another size than the part ordered passes every fit check
Found working #1592, 2026-12-21. check_model_fit judged a model only
against its own pads: offset, rotation, scale and Z. A footprint that
carries the model of a shorter can or a different chip case sits on its
pads perfectly, so render, STEP and any enclosure fit read the wrong
height. The pinned core board has three: C5, C6 and C311 carry EasyEDA's
CAP-TH_D10.0-H16.0 model (a 10x16 mm can) while parts.json orders
C88733, a 10x20 mm Rubycon, 20 mm seated max.

Now check_model_fit reads parts.json (beside the board, in parts/ or
../parts/, or --parts) and warns model_height_mismatch when the model's
top above its own side of the board is more than 0.3 mm from the part's
LCSC Height Above Board, Height - Seated (Max) or Height (the largest
figure of a range), and model_case_mismatch when the model's file name
names one chip case and the package another (1608Metric read as 0603).
The row is found by refdes, else by the footprint's LCSC field. A part
with no stated height is counted, not judged; Switch Height is left out
(on LCSC it can mean the actuator, not the body). A model already found
floating or sunk into the board is not judged again. The core ledger
holds the three caps as real; J2's RJ45 (13.84 mm model, 13.5 mm stated)
waits on the HanRun drawing.

Lesson: a model that fits its pads can still be the wrong part; check it
against what was ordered, not only against the footprint.

Triage: now L1 | target L1 | owner scripts/check_model_fit.py | status done | note tests/test_model_fit.py (taller model warned; stated band, range and Max quiet; LCSC-field match; chip case parse)
