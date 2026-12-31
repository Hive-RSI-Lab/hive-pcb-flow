## 2026-12-31 [checks] A guess outranked the model's + and -
`dfm` failed D1 on both Hive Pulse boards as an LED drawn the wrong way round. It
was right. LCSC's model of C2296 names pad 1 "+" and pad 2 "-", the maker's
datasheet agrees, and the outline's cut corners are at pad 2, the cathode.
`cpl_verify.polarity_mark` knew only K and A from a model. On "+" and "-" it
asked again without the model, and then the name `LED0805-R-RD` alone gave pad 1
= K. The false alarm had been copied into two design documents as a real fault.

Lesson: when a fallback drops the evidence and goes back to a guess, the answer
is worse than none. Read what the source does say before you leave it.

Triage: now L2 | target L2 | owner scripts/cpl_verify.py | status done | note tests/test_cpl_verify.py
