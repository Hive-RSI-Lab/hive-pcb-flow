## 2026-12-27 [silk][power] A power connector needs its + printed
#1595, half of items 11 and 12. Several checks asked what a reversed supply
breaks, and none asked whether the board says which wire is +. `check_silk`
wanted a word by each pin of a hand-wired connector, and "1" and "2" were enough.

It now warns `power_polarity_unmarked` when a two-wire power connector has no +,
- or net name in sight that is nearer its own pad, keyed plugs and barrel jacks
included. A + or - by the other pole is `silk_polarity_wrong`, an error. On our
boards neither is raised: the two-wire power connectors with no mark at all
(J101 on rf-de-20m is one) already get `pin_labels_missing`.

Lesson: print + beside the supply pad of every power connector, outside the
part's body, and read which pad it is from the net, not from the pin number.

Triage: now L2 | target L2 | owner scripts/check_silk.py | status done | note tests/test_silk_words.py, mutants power-plus-unmarked and power-plus-wrong-pole
