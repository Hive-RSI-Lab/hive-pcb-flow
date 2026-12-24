## 2026-12-24 [power][check] The plot was taken at another input voltage than the one we assumed

A board guide printed an output ripple plot without its input voltage. We
assumed 15 V, froze the prediction, and it landed within 15 % of the reading.
The switch node on the same plot swings about 7.6 V, so the board ran from about
7.5 V, and at that input the prediction is 41 % low. The agreement was luck.

Lesson: before a measured plot is scored, read its operating point off the plot
itself (switch-node swing, duty, period) and compare it with the one predicted.
If they differ, don't score the frozen value, whichever way it falls, and say so.

Triage: now L1 | target L1 | owner eng/sim | status done | note eng/sim/cases/tps54331-evm.yaml, row ripple_7v5
