## 2026-12-24 [routing][freerouting] A session saved at the time limit was thrown away

A 10-layer FPGA board ran Freerouting for 80 minutes and never ended pass 1.
At the job timeout Freerouting saved its session, as #1565 made it do.
`route_auto` only took a session with an unrouted count, and that count comes
from the log line at the end of a pass, so the session was dropped without a
word. Imported by hand it closed 71 connections (484 open to 413) with no DRC
error.

Lesson: a missing count is not a missing result. A session cut off mid-pass now
ranks behind every counted one, and DRC decides: it is kept only when it leaves
fewer connections open and no more errors than the board had
(`facts.unfinished_sessions`).

Triage: now L2 | target L2 | owner scripts/route_auto.py | status done | note tests/test_route_auto.py
