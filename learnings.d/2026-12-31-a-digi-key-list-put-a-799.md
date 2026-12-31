## 2026-12-31 [bom][parts][fab] A Digi-Key list put a $799 reel on the order for one diode
hw-lab's electrometer and precision-daq, 2026-12-31. MDD's SMAJ5.0A is on the
boards, and Digi-Key sells MDD's only by the 5000. distributor_bom.py kept to
our maker, so one diode cost $799, though Littelfuse, Bourns and three more sell
the same number in ones. For the 1N4148WS, where ours isn't sold, it took the
first maker that wasn't weaker: MDD's again, 12000 for $823.

Now, of other makers' parts that aren't weaker, one with stock that sells as few
as the build needs is taken first. It also replaces our maker's part when that
costs over $10 more for its minimum, and Notes say what ours would cost. A
weaker part never replaces ours.

Lesson: a part sold only by the reel isn't on sale to someone who needs one.

Triage: now L1 | target L1 | owner scripts/distributor_bom.py | status done | note tests/test_distributor_bom.py (test_a_reel_is_not_bought_for_one_part, test_a_weaker_part_never_replaces_our_own_reel)
