## 2026-12-22 [pcb][power] A gate driver that only just woke up
Found working #1629, 2026-12-22. A gate driver keeps its outputs off until its
supply passes the undervoltage lockout. The datasheet prints a typical and a
maximum, designs were read against the typical, and no check held the supply
to either. On three saved boards with gate drivers, two had the threshold only
in a pin note or nowhere in the extraction.

Now extractions have a `uvlo` field for the maximum rising threshold, and
check_ratings warns `driver_uvlo_margin` when a driver's lowest supply is under
1.10 times it. It uses the rail's stated minimum when there is one and says so
when there is not. The 10% is a starting figure, not a measured one.

Lesson: write the lockout's maximum, not its typical, into the extraction, and
state the rail's minimum in constraints: a driver on a rail that clears the
typical threshold can still fail to start.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_1629.py, mutant driver-uvlo-over-supply
