## 2026-12-22 [route_cleanup][route_edit][uuid] A remove that finds nothing is a silent no-op
`route_edit` takes a `remove` whose uuid is not on the board as already done ("absent"). KiCad
gives a track a new uuid on load when the one in the file is malformed, so `route_cleanup` added
the two new legs and left the old slanted track beside them, and DRC (same net) said nothing. The
status and the error count both looked right; only a test that read the copper back showed it.
A caller that replaces copper must check that each remove came back `removed` (`_all_removed`),
and a test of an edit should assert the pieces left on the board, not only the report.

Triage: now L2 | target L2 | owner scripts/route_cleanup.py | status done | note tests/test_route_cleanup.py test_a_track_kicad_cannot_find_by_id_is_an_error
