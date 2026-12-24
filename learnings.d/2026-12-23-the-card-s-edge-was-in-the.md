## 2026-12-23 [placement][gate] The card's edge was in the connector's footprint
Found on a PCIe card. KiCad's BUS_PCIexpress footprints draw the finger tab and
its key slot on Edge.Cuts themselves, and the board's own lines stop at the two
ends. KiCad reads the two together. The outline parser read only the board's
lines, found no closed face, and the place gate died on the bounds of an empty
polygon ("cannot convert float NaN to integer").

Now, when the board's own lines have a loose end, the Edge.Cuts lines and arcs
in footprints join them. A slot a footprint mills in a board that already
closes is still not a face of the outline.

Lesson: an outline that comes back empty may be drawn in two places. Look for
the missing piece in the footprints before you redraw it on the board, or the
edge is cut twice.

Triage: now L2 | target L2 | owner scripts/lib/geom.py | status done | note tests/test_geom.py (a finger tab at 0 and 90 degrees; a milled slot leaves the outline alone)
