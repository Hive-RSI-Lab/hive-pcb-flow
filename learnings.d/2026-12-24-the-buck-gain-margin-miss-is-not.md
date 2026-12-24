## 2026-12-24 [power][check] The buck gain margin miss is not the averaging

The buck block reads gain margin 8 to 10 dB too high on two TI boards and none
on two more. The easy suspect was the averaged model near fsw/2. Stepping the
same circuits cycle by cycle (`python -m eng.sim.switched`) gives the same
answer within 2 dB, so a better averaged model would not help. The miss is the
default ESR, a higher real loop gain, and phase lag the sheets don't state.

Lesson: before improving a model that misses a measurement, build the finer
version of the same circuit. If the two agree, the missing thing is an input or
an effect, not the approximation. Enter `esr` for the caps really fitted.

Triage: now L2 | target L2 | owner eng/sim | status done | note eng/tests/test_sim_switched.py
