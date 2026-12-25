## 2026-12-24 [placement][sourcing][checks] A stated wish that no gate read, and three readers that asked too much
A new user took a small sensor board from a sentence to fab files with only the
docs. Every gate passed, and four small things in the tools cost them time or
hid a fault.

- `placement.sides` said the USB-C socket goes on the front. It started on the
  back. The annealer keeps its hands off a pinned part, so it stayed there,
  listed the fact and passed. The place gate never read `sides`. It is now an
  error, `pinned_side_wrong`.
- The hot-plug run looked for a regulator's rating by the refdes in parts.json.
  The part-sourcer's own instructions say a row names no refdes. The rating was
  on file and the peak went "not judged". It now goes by the part's LCSC number.
- The parts search by category asked JLC for 250 rows a page. JLC answered 25,
  50 and 100 and refused 101 and up, with an answer that reads like an outage.
- check_calcs asks for a fuse's calculation and could not read "0.5A", since the
  value reader knows ohms, farads and henries.

Lesson: a constraint has two readers, the tool that obeys it and the gate that
checks the result. When one is added, add the other. And an unread value in a
"not judged" list deserves one look at why it was not read.

(from the cloud test of 2026-12-24, report 08)
Triage: now L2 | target L2 | owner scripts/place_metrics.py | status done | note side_violations in placelib with a gate test; LCSC lookup, page size and fuse values each have a test
