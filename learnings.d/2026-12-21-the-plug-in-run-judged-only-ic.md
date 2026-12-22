## 2026-12-21 [sim][power] The plug-in run judged only IC pins, one way round, at a USB entry

Found working #1619, 2026-12-21. `sim_inrush.py` closed a live source onto
the entry and compared the ring with IC pin ratings, and nothing else: not
the surge through a reverse-protection FET, not a supply lead connected the
wrong way round, not the input capacitors' own voltage ratings. A jack or a
2-pin header was not an entry at all.

Now every connector on one ground and one supply rail is plugged in, both
ways round, and three more kinds are judged: `hotplug_fet_idm`,
`hotplug_reverse_overvoltage` and `hotplug_cap_overvoltage`. The path is
followed through a fuse, a series diode and a passively gated FET; a fuse
left open hid everything behind it on the first real board tried.

Lesson: a transient run has a peak for every part on the path. Judge each of
them against its own rating, not only the part the finding named.

Triage: now L2 | target L2 | owner scripts/sim_inrush.py | status done | note tests/test_power_paths.py
