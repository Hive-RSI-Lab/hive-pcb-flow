## 2026-12-18 [sim] Coupled feeds read one line per feed miss the pair by 10 dB
Found on the optics-lite QSFP-DD band solve, 2026-12-18. emboard.study fitted
each port's feed as its own line (one Z0, one eps_eff) and split V/I into
waves with it. A differential pair's two feeds are coupled: the wave on each
is a mix of the odd mode (59 ohm, eps 2.61 on the bare 0.2718/0.20 pair) and
the even mode (82 ohm, eps 3.07), and no single line fits both. On a bare
8 mm pair the old read gave 70 ohm per feed and missed SDD11 by up to 15 dB
and SCC11 by 23 dB against the modal line, while the S still passed
P370's passivity and reciprocity check.

Now `--pair I,J` (study(pairs=...)) reads two feeds as one pair: even and
odd lines fitted on the sum and difference of their probes, and each feed's
V/I split with both modes. On the same pair the modes land within 2% of the
2D field solve at zero copper thickness and SDD11 within 0.7 dB.

Lesson: a passivity check does not catch a wrong de-embedding. Pin the
fitted feed Z/eps to a 2D solve of the same cross-section before trusting
the S, and read the 2D solve at the deck's copper thickness (zero), not the
board's (35 um moves the pair's Zdiff from 117 to 107 ohm).

Triage: now L2 | target L2 | owner scripts/lib/emboard.py | status done | note tests/test_emboard.py::test_live_board_coupled_pair_reads_its_modes
