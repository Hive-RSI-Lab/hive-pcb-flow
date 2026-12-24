## 2026-12-24 [schematic][layout] A later pass undid the rows a front end had placed
Found on the schem-readable electrometer redraw, 2026-12-23 and 24.

A guarded front end now draws its converter's supply capacitors in rows under
the converter, and the 0 ohm link between the two grounds below them. On the
real sheet the -2V5A row still stood across the page: `_lift_feet`, which runs
later, saw a small supply-only group and moved it beside another mark of the
same supply. The small test board had no such mark, so its test passed.
`_lift_feet` now leaves the front end's own rows alone.

The title pass then put "Supply capacitors" over the lower of the two rows,
where it seemed to name that row only. These titles now try the first row
before any other place.

A pass that places parts needs a check of the finished sheet, after every later
pass has run.

Triage: now L2 | target L2 | owner scripts/schem_layout.py | status done | note tests/test_schem_layout.py (a front end's supply capacitors stand under its converter, _lift_feet moves none of them, the heading is over the first row)
