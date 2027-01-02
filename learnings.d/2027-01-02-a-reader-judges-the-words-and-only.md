## 2027-01-02 [silk] A reader judges the words, and only from the facts on its sheet
Three lists of planted faults had 21 with wrong or harmful words. pcb-flow caught them one
rule at a time, and each new list brought words no rule knew: "12V OUT" beside 20 V,
"KEEP" at a link that must be cut, "CLEAN WITH ACETONE".

`scripts/check_words.py` writes every text beside the brief, the nets, the holes and the
stack, and a fresh model judges each one. It found 19 of the 21 and none of the 32 harmless
edits. Both misses were the sheet's: it left out that the corners are round (a V-cut can't
follow an arc), and that KiCad's hole sizes are finished sizes. The reader had said so itself
for the second: "the sheet never says whether they are drill sizes or finished sizes".

The same work showed that KiCad writes a text's size as `(size HEIGHT WIDTH)`. Four scripts
read it the other way round, so letters too narrow were reported as too low.

Lesson: when a reader misses something, look first for the fact its sheet left out. Don't
add a hint to the prompt about the fault.

Triage: now L2 | target L2 | owner scripts/check_words.py | status done | note tests/test_check_words.py
