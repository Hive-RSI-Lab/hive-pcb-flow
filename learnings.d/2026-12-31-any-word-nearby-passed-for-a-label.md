## 2026-12-31 [checks] Any word nearby passed for a label
Four faults of 28 on a list no check had seen (`projects/layout-test`):

- A connector's two pin names went under its body and nothing was said. The board
  prints `+12V 1A  -12V 0.3A  +5V 0.5A` on the back, and that passed for the pin
  names. The connector also has two supplies and no ground, so it was never asked.
- Three lights lost their labels. `+12V`, a pin's name on the connector next door,
  and `U3 HOT` passed for theirs.
- One part's reference was hidden. The report listed it as a fact, which nobody
  has to answer. It is now `refdes_missing` when a tenth of the parts or fewer lack one.
- The ground plane was drawn as a grid. Nothing looked at how a zone is filled.
  dfm_check's `dfm_hatched_plane` does now, on rigid boards.

Lesson: a word near a part is that part's label only if it is about that part. Ask
what else the word could name before you count it.

Triage: now L1 | target L1 | owner scripts/check_silk.py | status done | note tests/test_silk_words.py, tests/test_hatched_plane.py
