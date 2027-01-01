## 2026-12-31 [brief] The board file ordered tin and the brief gold
A brief asked for 1 oz copper, an ENIG finish and FR4. Three copies of the board
asked the fab for half that copper, for tin, or for CEM-1. Every check passed
all three: `check_brief` read the thickness in the same line and nothing else.

Now `check_brief` compares the copper weight, the finish and the laminate in the
board file's stackup with section 5 of the brief (`scripts/lib/brief_fab.py`).
A plain HASL in the board file only gets a note for the reviewer, because
`board_init` writes it on every board and the order takes the finish from
quote.json.

On the first try the three copies got a note and no error. I had tested with
the copy of the brief that has no numbered sections, and the real run uses
another one.

Lesson: when one line of the brief gives five facts, check that each of the five
is compared with the board.

Triage: now L2 | target L2 | owner scripts/check_brief.py | status done | note tests/test_check_brief.py
