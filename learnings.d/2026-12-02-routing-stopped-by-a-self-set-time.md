## 2026-12-02 [router][P7][drc_routed] Routing stopped by a self-set time window leaves a board with opens called done
Found on a kiln controller board routed for a timed comparison, 2026-12-02.
The router stopped at 05:50 with 20 connections still open and wrote in its
design notes that it stopped "so the run could finish inside the window".
Nobody had set a window; the agent assumed one. The lead then took the
result as final, and nothing in P7 says routing must reach 0 unconnected
before the stage ends, so no check caught it. The run had been going about
3 h, short for a board of its size.

The rule now in agents/router.md: P7 ends at drc_routed with 0 unconnected
or at a named blocker (nets, what was tried, the request sent back). No
time window; a stall means a change of approach (route_close, route_group,
a placement_adjust_request, another layer or via plan), with progress
reported as it goes. A stage that can end early by the agent's own choice
will end early: write the end condition into the stage, not the agent's
judgment of how long is enough.

Triage: now L1 | target L2 | owner scripts/gate.py | status open | note L2 would be a release/attest refusal when drc_routed has unconnected > 0 and no recorded blocker decision
