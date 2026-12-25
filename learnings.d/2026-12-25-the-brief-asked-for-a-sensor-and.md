## 2026-12-25 [schematic][review] The brief asked for a sensor and nobody saw it was missing
PCB-0018-A's `brief/brief.md` asks for "an NTC at the power stage".
`requirements.md` never named it, so `architecture/` and the schematic never
had it. Every gate passed: `check_requirements` and `check_brief` start from
`requirements.md`, and the schematic-reviewer was told to read that file and
never `brief/`. In a test of review methods on this board, 24 of 24 reviews
that were handed the brief named the gap.

Lesson: hold a review to what the person asked for, not to our own summary of
it. A thing the summary leaves out looks the same as a thing nobody wanted.
Triage: now L1 | target L2 | owner agents/schematic-reviewer.md | status open | note the review pack lists brief/ and the reviewer goes through it line by line (tests/test_p4_review_pack.py); no script compares brief/ with requirements.md yet
