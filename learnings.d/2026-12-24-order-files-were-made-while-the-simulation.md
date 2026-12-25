## 2026-12-24 [fab][gates][sim] Order files were made while the simulation gate was recorded failing
Found working #2257, 2026-12-24. A flash-driver board got its upload zip
with `sim_due` recorded 'fail' in state.json: its analog inputs and its
regulators had no bench at all. fab_export's refusal (#1604) read only the
board's own gates (drc_routed, verify, dfm and the two release re-runs), so
nothing was said. The open question on that board turned out to be real: its
LED current loop loses its margin with a longer cable.

Now stale_gates lists erc, sim_due and sim as well when they are recorded
anything but pass, and the zip is refused (--allow-unreleased still zips and
the manifest names the gates). place and drc stay out: a routed board
outgrows them. A gate that never ran is not listed; the release ladder
(scripts/lib/releaselib.py) asks for those.

Lesson: a check that stops the order must read the design's gates too, not
only the layout's.

Triage: now L2 | target L2 | owner scripts/fab_export.py | status done | note tests/test_fab_stale.py (each of erc, sim_due, sim failing refuses the zip; an old place or drc fail does not)
