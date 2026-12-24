## 2026-12-24 [placement][mating] Two tables held the same fact about a terminal and only one of them knew it
On PCB-0024-A both power terminals (KF128-5.08) faced into the board: a wire
would have had to cross 84 mm of parts to reach them. The board passed every
check. The layout table (layoutimpl.WIRE_ENTRY_FAMILIES) had said since July
that a KF128 takes its wire at local +Y. The mating table
(reference/connector_mating.yaml) had no row for it, so check_mating never
judged the part, and a test even held it to be a top-entry block.

The table now has the row, and a test asks the mating table about every family
the layout table names. The seven boards here with a KF128 were run again: only
PCB-0024-A had the fault. The far face of a KF128 has a small slot per pole that
looks like an opening in a render; no wire goes in there.

A Molex right-angle header under its part number (39-30-1xx0) is matched too.

Lesson: when a fact about a part is written in two tables, add a test that reads
both. A check that has never heard of a part passes it without a word.

Triage: now L2 | target L2 | owner scripts/check_mating.py | status done | note tests/test_mating.py asks the mating table about each family in layoutimpl's wire-entry table
