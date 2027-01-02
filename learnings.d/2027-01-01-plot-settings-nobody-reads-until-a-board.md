## 2027-01-01 [fab] Plot settings nobody reads until a board is plotted by hand
Four planted faults passed every check: the saved plot settings left out the back
mask, put the parts' drawing on every layer, or counted from another origin than
the drill file, and the stack asked for white print on a white mask.

`dfm_check` now has a `plot_settings` family that reads them from the board file.
`fab_export` names its layers itself and ignores the first three, so the findings
say they are about plotting by hand.

The layer numbers changed between KiCad versions. The rule reads them from the
file's own `(layers ...)` table. Over 171 boards only the origin rule speaks, on
four copies of three designs. OrangeCrab's own files show the mix it warns of: its
Gerbers and drill file count from the page's corner, its placement file doesn't.

Lesson: a setting our own export ignores can still spoil an order, because the next
person opens the board in KiCad and presses Plot.

Triage: now L2 | target L2 | owner scripts/lib/plot_settings.py | status done | note tests/test_dfm_plot_settings.py
