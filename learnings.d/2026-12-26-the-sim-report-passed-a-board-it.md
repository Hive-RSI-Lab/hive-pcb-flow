## 2026-12-26 [power][check] The sim report passed a board it never simulated

`sim_blocks.py` said `pass` on PCB-0021-A, a lithium battery boost, with 0 of its 3
regulators simulated. The boost runs from +SYS, and constraints gave no voltage for that
rail, so every block was skipped and no finding was left to turn the status. The report
now has a finding when a board has blocks and none of them was judged, whether they ran or
not. With +SYS declared at 4.4 V the charger's rail, the boost and the power-up run.

Lesson: a check's `pass` needs at least one thing it judged. Test it with an input where
every item is skipped.

Triage: now L3 | target L3 | owner scripts/sim_blocks.py | status done | note tests/test_sim_blocks.py::test_a_board_whose_every_block_was_skipped_is_no_pass; a board with some blocks judged and others skipped still passes, with the count in `coverage`
