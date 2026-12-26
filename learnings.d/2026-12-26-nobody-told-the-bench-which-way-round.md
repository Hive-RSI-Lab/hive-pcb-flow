## 2026-12-26 [assembly][fab] Nobody told the bench which way round the part goes
Reviews of finished boards kept asking for the same missing paper. The release
held gerbers, a parts list and a placement file, and nothing a person could
read at a bench: which pad is pin 1, where the cathode is, which lands stay
empty, which connector goes on by hand after reflow. Those facts were in the
footprints and in the parts notes all along.

Lesson: every build writes an assembly drawing with the parts lists, from the
same data. Where a polar part's footprint doesn't say which pad is which, the
drawing marks it "?", and its note has to say it in words.
Triage: now L1 | target L1 | owner scripts/assembly_drawing.py | status done | note bom_cpl.py writes fab/<board>_assembly.pdf; attest names hand-fitted and DNP parts when it is missing or of an older board; tests/test_assembly_drawing.py
