## 2026-12-30 [si][vias][checks] Ground vias move a via pair's loss as much as the model's own error
Issue #1991, optics-traffic, 2026-12-30. The trained model behind `via_pairs`
was asked about a pair without its ground vias, because its blocked frequency
does not use them. Its loss does. Taking the ground
vias away, or moving them, changes what the model says by up to 0.35 dB at
8 GHz. Its worst miss there is 0.14 to 0.29 dB. A loss printed without them
would have had a range that was too narrow.

`pairvia.returns` now sends the real ones. On optics-traffic 18 of 46 pairs
have a ground via closer than any the model learned from (0.71 to 0.83 mm
beside the pair, against 0.87 mm), so those get a reason and no loss.

Lesson: before a model's new output is printed with an error range, vary each
thing the question leaves out. If one moves the answer as much as the range,
send it, or widen the range.

Triage: now L1 | target L1 | owner scripts/lib/pairvia.py | status done | note tests/test_pairvia.py (ground vias from the middle of the pair; the loss and its range are kept)
