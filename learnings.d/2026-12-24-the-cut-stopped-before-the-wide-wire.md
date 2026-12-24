## 2026-12-24 [pcb][signal-integrity] The cut stopped before the wide wire did
Found on boards/optics-traffic's network pairs, 2026-12-24. The pairs run wide
over a cut in the nearest ground, so that the next ground down sets their 100
ohm. The generator ended the cut where the two wires part, but each wide wire
ran on for 0.6 to 1 mm to its via, back over the near ground, at 67 ohm or less.
check_diffpair passed all twelve pairs at 99 to 101 ohm: it judges the length
where the wires run side by side, and the lead to the via is not part of that.

Now such a stretch is a diffpair_uncut_lead warning from 0.5 mm on one wire, and
a shorter one is listed under the layer's uncut_leads.

Lesson: when a plane is cut to let a wire be wide, end the cut at the wire's via
or pad, not at the end of the coupled run.

Triage: now L2 | target L2 | owner scripts/check_diffpair.py | status done | note tests/test_t2_diffpair.py, mutant diffpair-uncut-lead
