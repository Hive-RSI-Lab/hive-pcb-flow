## 2026-12-26 [routing, planes, diagnostics] A failed route or bridge says what stops it, and where

One two-layer routing run left several failures that named no cause (#1960).

- `plane_repair --repair` said only "no legal same-layer bridge or via
  jumper". It now tries nothing more, but reads the last and easiest rung
  again and names, for each layer and for the jumper, which piece stopped it
  and the nets, board edge or rule area in its way (`tried`).
- `mazeroute` searched the ends with 1 and 2.5 times the margin round them, so
  a way round outside both read as "no path". It now searches the whole board
  as well, at up to 0.1 mm. The bound is a count of cells for one search and
  for all of a router's together, not a clock, so a run repeats. An error
  lists each window and what it came to, and tells a pad that can't get out on
  any layer from a way that is blocked between two free ends.
- `route_edit` could not change what an existing pour does with fill that
  reaches no pad: `set_zone_islands` does. `--refill` alone refills and
  nothing else. An ops file with an empty list is still an error.
- The note on a stalled run now tells pads shut in by fixed copper (review the
  placement) from the others (review the layers).

The clearance of a stitching via to a net with a stricter rule was already
fixed (#2090).

Lesson: when a search finds nothing, report how far it looked and what stands
at the edge of what it could reach. "No path" from a window is a fact about the
window.

Triage: now L2 | target L2 | owner scripts/plane_repair.py, scripts/lib/mazeroute.py, scripts/route_edit.py, scripts/lib/routeruns.py | status done | note tests in test_plane_repair, test_mazeroute, test_route_edit_eco and test_routeruns; a layer count is suggested, never required
