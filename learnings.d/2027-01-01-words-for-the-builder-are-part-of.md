## 2027-01-01 [silk] Words for the builder are part of the circuit
Three planted faults passed every check. CUT was gone from the closed solder link that
bridges the power switch, so OFF did nothing. The front copper said BOT and the back
copper TOP. "SPRAY BOTH SIDES WITH SILICONE COAT" was printed on a board whose fuse is a
resettable one; Vishay's handling note (29264) rules silicone out on those.

`check_silk` now asks for words by each solder link that is closed as made, holds TOP,
BOT and layer numbers to the copper layer they stand in, and holds a call for a coat to
the parts that must stay free of it. Over 469 boards it speaks on four, each time about
links with no words by them. On PCB-0022-A the plan says JP1 and JP2 are cut for 5 V
strips, and the board doesn't say it.

Lesson: when a part needs something done to it by hand, print that by the part, and have
a check ask for it.

Triage: now L2 | target L2 | owner scripts/lib/builder_words.py | status done | note tests/test_builder_words.py
