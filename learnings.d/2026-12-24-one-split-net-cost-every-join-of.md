## 2026-12-24 [pcb][routing] One split net cost every join of the pass
Found on boards/optics-traffic's wiring, 2026-12-24. The maze finish took a
10-layer card from 461 open items to 90 in one pass. Four of the nets it had
ripped to get there never found a way back, so the island guard put the board
back as it was before that pass, and 371 joins went with it. The second try
without ripping, which would have kept most of them, was skipped: the pass had
used up --finish-s.

Now the joins of that pass that ripped nothing are laid again on the restored
board, with one refill and DRC and no search, and kept if fewer items stay open
and no error type grows (facts rip_joins_back). The try without ripping still
runs when there is time, from the DRC of that board.

Lesson: when a guard undoes a batch, put back the part of the batch the fault
has nothing to do with. Don't leave it to a retry that needs the time again.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_route_finish_islands.py, tests/test_route_auto.py
