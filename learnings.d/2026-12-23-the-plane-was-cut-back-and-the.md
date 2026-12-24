## 2026-12-23 [planes][check] The plane was cut back and the plan was not

Reviews of finished boards kept finding pours that were missing, not regrown
after a resize, or planned with a rectangle at another origin (#1623).
planes_gen clips a region to the outline and says nothing about what is lost,
and no check read the plan again on the finished board. Run on 16 boards that carry a plan, the
new comparison found a supply plane cut back to 76 % to make room for signals
while its entry still said the whole board, a rectangle whose area had been
given to another net, and one lying 57 % in a notch of the outline.

Lesson: a plan kept beside the board has to be compared with the board at the
end, or the next run that reads it undoes a change made by hand. Don't compare
raw areas: good pours fill 52 to 87 % of their rectangle on a layer with
tracks. Take off what the pour could not have taken first, and hold the zone's
outline to the 90 %, not its fill.

`check_current` now compares each `planes[]` entry with the outline and the
pours: plane_region_off_board, plane_not_poured, plane_pour_short.

Triage: now L2 | target L2 | owner scripts/lib/plane_region.py | status done | note tests/test_plane_region.py; mutants plane-region-off-board, plane-not-poured, plane-pour-short
