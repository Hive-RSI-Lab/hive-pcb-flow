## 2027-01-02 [dfm] Copper that touches is not copper that holds
Four planted faults at pads passed every check, or were caught for the wrong reason. A
0.5 mm gate track stopped at its pad's rim, joined by a neck 0.17 mm wide. A power jack's
spare pin left out its copper rings, and the gerbers shipped a bare sleeve. A solder link
meant to be cut had a copper bar 1.9 mm longer than its pads on each side, and another had
its printed cut line 1.6 mm beside the bar.

`dfm_check` now measures the copper a track shares with what it joins
(`track_barely_joins`) and looks in the gerbers for the ring round each pin
(`dfm_ring_missing`). `check_net_tie` asks if one cut between the pads opens a closed link
(`link_bar_past_pads`, `cut_line_off_bar`). The netlist compare took the pour beside the
bare sleeve for the pin and called it a short; it also missed a real open there. A
plated hole is now copper of its own.

Lesson: a board file says what a pad should be. Look in the gerbers for what ships, and
measure the joint itself, not the track that leads to it.

Triage: now L2 | target L2 | owner scripts/lib/thin_join.py | status done | note tests/test_thin_join.py, tests/test_ring_missing.py, tests/test_cut_link.py
