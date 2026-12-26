## 2026-12-26 [power][check] TI printed one loop plot in two guides, and we counted it twice

The TPS54318 board's guide (SLVU330) shows the loop plot of the TPS54218 board's (SLVU331),
the same picture pixel for pixel. We had scored both boards against it since the slope ramp
work, and used the TPS54318 as one of two blind boards when its plot had already been read
under the other name. The sign was in the guide: its table says 35 kHz and 74 deg, and the
plot shows 45 kHz and 54 deg. We had put that down to a loose table. The TPS54623's guide
does the same with the TPS54622's plot. The TPS54318's three numbers no longer count, and the
score went from 100 of 191 to 98 of 188.

Lesson: when a guide's table and its plot disagree by more than the plot can be misread,
the plot may be another board's: pull the pictures out of the sister chips' guides
(`pdfimages`) and compare them before you count it.

Triage: now L3 | target L3 | owner eng/tests/test_sim_measured.py | status done | note test_no_loop_plot_counts_twice fails when two cases carry the same crossover, phase margin and gain margin; a copied load-step plot is still caught by eye only
