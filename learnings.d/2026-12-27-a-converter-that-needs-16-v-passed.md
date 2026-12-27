## 2026-12-27 [pcb][ratings] A converter that needs 16 V passed on a 15 to 20 V input

An open-source power board takes 15 to 20 V. Its +12 V converter, a
P78E12-1000, needs 16 to 36 V, so the lower end of the board's own input range
is under what the part is rated for. check_ratings compared each supply pin
with its rail's one stated figure, 20 V, and said nothing.

Now each supply pin's recommended minimum is also held to the rail's stated low
end: `min` in constraints `voltages`, or a rail_budget source's `vout_min_v`.
It looks through one bead or fuse. A rail with no stated low end is not judged.

On ten of our boards that state a low end it found nothing new, and nine of
them had no supply pin it could judge: their extractions hold no recommended
row. Of the 167 parts in reference/extractions, 5 hold a supply minimum.

Lesson: state `min` for every input that has a range, and copy the datasheet's
recommended supply range into the extraction. Without both, this check is
silent.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_low_supply.py
