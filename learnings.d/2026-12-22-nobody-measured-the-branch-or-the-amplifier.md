## 2026-12-22 [pcb][si] Nobody measured the branch or the amplifier's own output
Found working #1632, 2026-12-22. check_si measured a fast net's longest run and
its neighbours. It never looked at a branch off that run, though an edge comes
back off an open end the same way. And a class-D amplifier's outputs were no
aggressor to it, because their names match no signal class, so an audio input
could run beside one and pass.

It now warns on a branch that dead-ends more than a sixth of the net's rise
time away (si_stub_long), and on an amplifier input that takes more than 1% of
its peak signal from a class-D output (classd_aggressor). Neither fires on the
32 saved and golden boards it was run over. The longest branch there takes 101
ps of the 333 allowed, and ground pour lies between output and input on all
three class-D boards. So both limits are the issue's starting points, tried
only on two golden mutants and test boards. An audio input is not matched at
both ends as the formula assumes, so its real noise is at least the figure.

Lesson: judge all of a net's copper, not only its main run, and count a part's
own switching pins as aggressors to its inputs even when no name says so.

Triage: now L2 | target L2 | owner scripts/check_si.py | status done | note tests/test_check_si_1632.py, mutants si-stub-clock and classd-input-beside-output in tests/golden/manifest.d/check_si.yaml
