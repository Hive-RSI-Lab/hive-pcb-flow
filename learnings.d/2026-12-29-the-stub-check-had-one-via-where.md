## 2026-12-29 [pcb][signal-integrity] The stub check had one via where the board has two

Found on optics-traffic (#1991). check_via_stubs gives each via of a pair its
own quarter wave, an upper bound that knows nothing of the partner via 0.8 to
1 mm away. Over 299 pairs solved in 3D the bound was 6.1 % off in the middle and
15.8 % at the 90th percentile. A model trained on those pairs is 3.6 % and 8.7 %
off on pairs it had not seen, but nothing on a board called it, so its answers
stayed in the repo that made it.
Now, with PCBFLOW_VIA_SURROGATE set to the model's command, the check's report
carries `via_pairs`: the blocked frequency and its range per pair, the pairs
left out and why, and how many fast vias have no speed. Without it the report
is the same as before on three boards.
Lesson: a model from another repo goes into a check behind a command that is
off by default, as a note. Its failure is a line in the report, never a verdict.

Triage: now L2 | target L2 | owner scripts/check_via_stubs.py | status done | note tests/test_pairvia.py
