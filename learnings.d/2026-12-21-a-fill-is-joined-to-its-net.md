## 2026-12-21 [plane_repair][zones][copper] A fill is joined to its net by touching a pad, not by covering its centre
Issue #1614. plane_repair counted a fill component as anchored only when
it covered a same-net pad or via centre. A thermal relief, or a pour that
ends on a pad's edge, leaves the centre bare, so fills that were joined
read as dead islands (12 on one board's inner GND, all false) and an open
between two such fills was never called a split. Real floating copper sat
in the report as a fact nobody read, with status pass.

Now a fill is anchored when it touches the pad's copper or the via's ring.
A fill with neither that a same-net track feeds is marked track_fed. What
is left is copper on no net: from 0.1 mm2 up it is a dead_copper_island
warning with net, layer, area and position. Over the repo's 173 filled
boards that is no warning, and one mutant's GND open, which KiCad's DRC
also lists, now reads as a split.

A warning gives exit 1 like any other check, so exit 1 from plane_repair
no longer always means "restore the snapshot": read the kinds first.

Lesson: test a connection on copper shapes; a pad centre is a coordinate, not copper.

Triage: now L2 | target L2 | owner scripts/plane_repair.py | status done | note tests/test_plane_repair.py (off-centre pad and via anchor; dead island warns in both modes; track-fed and under 0.1 mm2 do not)
