## 2026-12-30 [pcb][signal-integrity] The via model answered pairs only, and nobody could tell

Found while refitting the single-via model (#1991). check_via_stubs sent the
model each via pair and said nothing of the other fast vias, so a board whose
fast nets are all single-ended got an empty `via_pairs`, and it was read as if
single vias were covered. On five boards 250 fast vias had no word from
the model.
Now the same command gets those vias too, and the report carries `via_singles`:
the blocked frequency, the lowest and highest impedance with ranges, or why
there is no answer. The verdict is as before. An older command that knows only
pairs leaves `via_singles.error`.
Lesson: a note that covers part of a board names the part it did not look at.
An empty list reads as "nothing wrong".

Triage: now L2 | target L2 | owner scripts/check_via_stubs.py | status done | note tests/test_singlevia.py
