## 2026-12-26 [power][check] A TPS55340's real loop is slower than its data sheet gives

Two TI boards with this boost chip miss the simulated loop the same way: the
real crossover is 1.4 to 2.2 times lower and the phase margin 24 to 47 deg
higher. The second board was predicted before its plots were opened, to tell
whether the first miss was the chip or the board. Its real load dip was 1.4 to
1.5 times deeper than simulated. The sheet's 15 mOhm current sense gain looks
too low, 27.5 fits the second board, but that was picked after the plots and
nothing in the sheet explains it. So on a TPS55340 a low simulated phase margin
is likely a false alarm, and the simulated dip is too small. Measure both.

Triage: now L3 | target L3 | owner eng/sim/blocks/regulator.py | status done | note a boost's phase margin is never a pass and its load step passes thin under 1.6 times; eng/tests/test_sim_switched.py, eng/sim/MEASURED.md (Boost loop)
