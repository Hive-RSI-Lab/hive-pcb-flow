## 2027-01-02 [fab] Every saved setting has a list of good values
Three more planted faults passed every check: the drawing sheet plotted into all files,
plated board edges ordered for a board with no copper there, and a solder mask expansion
of -0.3 mm. The day before, `plot_settings` had learnt three other settings, each after
it was planted.

`scripts/lib/file_settings.py` holds all of them to one list and names what isn't on it,
so the next odd setting needs no rule of its own. To fill the list, 41 changes were
made one at a time on a real board, each plotted with KiCad 10.0.9. Most change
nothing; the negative plot, the drawing sheet and the format change every file.

Over 753 boards of ours it speaks on three, all with a planted stack fault. On KiCad's 19
demo boards it speaks on two. One of them asks for castellated pads and doesn't mark
its half-holes, so a plated hole cut by the outline counts as the copper it is for.

Lesson: when a second fault of the same kind slips through, list the whole kind and its
good values, and stop adding rules one by one.

Triage: now L2 | target L2 | owner scripts/lib/file_settings.py | status done | note tests/test_dfm_file_settings.py
