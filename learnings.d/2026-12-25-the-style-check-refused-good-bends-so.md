## 2026-12-25 [route][style] The style check refused good bends, so its report was ignored
On a network card the rounded bends that replaced a square corner were flagged:
bends drawn as short straight pieces read as off-angle, and rounded corners that
touch read as curves. The agent learned to ignore the report, so real findings
in it were ignored too.

Lesson: judge the shape of the trace, not one piece at a time. When a check
flags work a person would approve, fix the check the same day, and keep a
look-alike that must still fail beside each shape it now passes.
Triage: now L1 | target L1 | owner scripts/check_route_style.py | status done | note bends drawn as chords and touching corners pass; route_cleanup leaves such bends alone; tests/test_route_style.py test_bend_* test_corners_that_touch_pass
