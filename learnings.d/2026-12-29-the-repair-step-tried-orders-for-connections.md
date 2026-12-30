## 2026-12-29 [pcb][routing] The repair step tried orders for connections with no path

Found on the FBGA-153 maze fixture. After its passes the router lifts its own
routes near an open connection and lays them again in up to six orders. The
fixture leaves 52 connections open. In 9.4 hours the step made 93 tries, about
six minutes each, and joined 3 more connections; the run was then killed. The
passes themselves took 18 minutes. A connection with no path while every
nearby route is out has none in any order, and the step never asked.
Now it searches each open connection once with those routes out. If the one
being repaired has no path, the try ends there; any other with no path is left
out of the orders. An order already tried is not tried again.
Lesson: before a search over orders, test each item alone under the easiest
conditions, and drop the ones that fail.

Triage: now L2 | target L2 | owner scripts/route_finish.py | status done | note tests/test_route_finish.py
