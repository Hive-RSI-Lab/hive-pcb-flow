## 2026-12-21 [P3][research][knowledge] A part gap asked for a class the record validator did not know
Found on an ntc_front design run, 2026-12-21. coverage() asks every part
slot with a thin or missing layout section for the class
`datasheet-layout`, but CLASSES in knowledgelib.py did not list it. So a
record that answered the gap with the class the gap named failed
validation; the run patched its own copy of the tool to get past it.

Now the class is one constant, PART_CLASS, used by coverage() and listed
in CLASSES. Block and interface checklists use CHECKLIST_CLASSES, which
leaves it out: only a part slot is asked for it.

Lesson: a class one part of the tool asks for has to come from the same
list the validator checks.

Triage: now L2 | target L2 | owner scripts/lib/knowledgelib.py | status done | note tests/test_coverage.py (the class a part gap names lints and covers the slot)
