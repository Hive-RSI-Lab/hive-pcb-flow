## 2026-12-24 [assembly][placement] The port cages were placed a quarter turn and 12 mm off
A 100G network card's two SFP cages went into the placement file 90 degrees
round and 12.35 mm off their holes, and its QSFP cage 10.91 mm off. All three
parts were the right ones: every tab matched a hole once turned and moved. The
tool fits a part by its pad numbers. A cage's tabs are all ground, so the board
gives them one number and nothing fitted, and the file kept the footprint's own
turn and origin (the connector's, not the cage's). cpl_verify did say no_model,
which reads as "nothing to compare with"; only the picture showed the parts in
the wrong place.

A part whose board pads share one number is now fitted by its hole pattern:
every tab needs its own model pad within 0.15 mm, at one turn only. A symmetric
can still says no_fit.

Lesson: a part that can't be matched by number still has a shape. Before calling
it unjudged, try the shape; and look at the picture of every part the tool
didn't judge.

Triage: now L2 | target L2 | owner scripts/cpl_verify.py | status done | note tests/test_cpl_verify.py places a cage by its holes, with and without the connector's lands, on both sides
