## 2026-12-26 [placement][mating] The DB128L takes its wire from the other side than the DB128V
Found while clearing a mains supply's findings before an order (hw-lab k5349),
2026-12-26. Eight findings said both of its DB128L-5.08-2P terminals faced into
the board. They face out: the finding was wrong.

Two tables held the DB128 rows, and both said local +y. For the DB128V that is
right. The DB128L's footprint is turned round. A straight line through the
vendor's models (C430603 and C395868) at wire height runs 8.0 mm in from local
-y. From +y it stops on metal after 1.2 mm. The tall openings on +y are windows
onto the back of the clamp.

LEARNINGS.md:2902 is the earlier lesson this replaces. It called those windows
the entry from a side render, and told readers to turn J1 to 270 and J2 to 90.
A board that followed it has its terminals in backwards: check any DB128L
placed on that advice before it is ordered.

Lesson: give each footprint its own row. A family name shared by two parts says
nothing about which way either was drawn.

Triage: now L2 | target L2 | owner reference/connector_mating.yaml | status done | note tests/test_mating.py (test_a_terminal_the_layout_table_turns_is_judged_here_too), tests/test_cross_stage.py; replaces LEARNINGS.md:2902
