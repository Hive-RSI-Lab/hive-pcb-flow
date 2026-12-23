## 2026-12-23 [placement][routing] A short route gets the next seed before a new strategy
Found working #1666, 2026-12-23. When a route left nets open the guides offered a
nudge to the named parts or another strategy, never the cheapest try: the same
flow at another place_anneal seed. Measured on one board (107 signal nets, ten
seeds) the default flow's route closed 66 to 76 % of them by seed alone, and one
seed's route died. Picking a strategy and routing both it and the default did no
better than the default given two seeds (2 slots won, 6 tied, 2 lost). A second
board over five seeds came out even too. Both are dense boards; an easy one was
not tried.

Now agents/router.md asks for `next_seed` when the opens have no one cause, the P7
step of the full-run recipe takes it, and agents/placement.md restores the placement from
before the first anneal, runs the next seed and redoes what came after it.

Lesson: compare a new idea with the default flow given the same number of tries,
not with one run of it.

Triage: now L1 | target L1 | owner agents/placement.md | status done | note tests/test_next_seed_guide.py
