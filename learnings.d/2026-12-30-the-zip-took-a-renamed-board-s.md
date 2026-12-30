## 2026-12-30 [fab] The zip took a renamed board's old Gerbers too
PCB-0002-A was exported again after its files were renamed. fab/gerbers still
held the thirteen Gerbers of the old name, and fab_export.py zipped every file
in the folder: two F_Cu layers and two drill files in one order, from two
different layouts. All five gates passed, since dfm audits its own scratch
export. It showed only when someone listed the zip.

Now a Gerber, drill, job or netlist file this export did not write stays out
of the zip. The run names it on stderr and in the manifest's `left_out`, and
deletes nothing. A layer the board no longer has is caught the same way.

Lesson: ship the files this run wrote, not the files the folder holds.

Triage: now L1 | target L1 | owner scripts/fab_export.py | status done | note tests/test_fab_stale.py (an old name's files and a dropped inner layer stay out; a note to the fab still ships)
