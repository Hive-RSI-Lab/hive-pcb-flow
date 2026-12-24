## 2026-12-23 [pcb][routing] Each routing run looked like progress
A dense board's router was started again and again for a day. The open count went
215, 202, 126, 122, 97, 65, 63, 61 and then stayed at 29, and each run looked
worth it because the last one had closed something. It ended when
someone looked at the board: its connector loops had to cross each other, so the
layout had to be redrawn. The guide does say that what no run can close is a
placement or topology finding, but no run knew what the one before had ended
with. The saved boards show why nobody could see it from the files either: every
run had a new folder, and a few parts were moved between some of them.

Now route_close and route_finish keep each run's end count in route_runs.jsonl
beside the board, read the ones in the folders next to it, and set
`facts.stalled` when two runs in a row end within 10% of the one before. On the
saved boards (97, 65, 54, 55, 54) it speaks at the last run.

Lesson: when two runs in a row leave about as many connections open, stop
routing and look at where they are. Change the placement, or the nets and loops
that cross there.

Triage: now L2 | target L2 | owner scripts/lib/routeruns.py | status done | note tests/test_routeruns.py
