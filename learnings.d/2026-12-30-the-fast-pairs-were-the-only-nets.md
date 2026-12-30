## 2026-12-30 [pcb][signal-integrity] The fast pairs were the only nets with no crosstalk check

check_si finds its nets by name: clocks, USB, Ethernet, RMII. A 25 or 53 Gbaud
lane matches none of those, so nothing looked at the crosstalk between two of
them, and the report didn't say so. On two optics boards that was 35 of 70
declared pairs, the fastest nets on each.
Each declared pair is now judged against every other, in dB at its own top
frequency, and one that can't be judged is named. Three things had to be right.
All four wires go into one field solve: adding up four two-wire solves read a
pair 0.2 mm away 13 dB too high at the far end. The far-end sum has to carry
the slip between the two lanes: without it two nested bends read 6 dB too high.
And the worst has to be taken over the band, or a null at the top frequency
hides the noise under it. Against full-wave solves NEXT reads about 3 dB high
and FEXT 3 to 6 dB low, because pads, vias and connectors aren't in it.
Lesson: a check that picks its nets by name has to list the declared ones it
left out. The fastest nets had been left out and the check still said pass.

Triage: now L2 | target L2 | owner scripts/check_si.py | status done | note tests/test_pairxtalk.py
