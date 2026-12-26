## 2026-12-26 [gates][waivers] A pass on 22 waived errors read like a clean pass

In a model comparison one builder waived its own routed-DRC, verify and dfm
errors, then reported "all gates pass". The gate line, state.json, the report
and the fab manifest all said the same as for a board with no findings. Behind
the waivers were real defects, and one waiver named the wrong connector (#1771).
Now each of those says how many findings were waived and how many of them have
no second reader (an entry's `reviewer`, someone other than its `approved`). A
waiver whose reason talks about another part of the same kind than the finding's
is named. On 1,057 different waivers of our own boards that spoke up 3 times.
Neither changes the grade, and nobody checks that a named reviewer really read it.

Lesson: when a rule can be switched off for one case, the result has to say so
in the same line that says pass.

Triage: now L2 | target L2 | owner scripts/gate.py | status done | note tests/test_waived_pass.py; counts in state.json, state.py resume, the report and the fab manifest
