## 2026-12-26 [rules][drc] A 57 V rule the part's own pads could not meet

rules_gen writes one clearance rule for a high-voltage net against everything.
Where a part's own pads sit closer than that, DRC fails however the board is
placed and routed, and that came out only after routing (#1641). rules_gen now
reads the finished rule file the way KiCad does, last matching rule first, and
names each part and its tightest pad pair in `hv_unmeetable_at_pads` and
`warnings`. On eight of our boards with high-voltage rules it names 11 cases (a
part and its rule) on three boards, 37 pad pairs, and KiCad's DRC flags those
37 and no others inside one part. Two parts are GaN switches with 0.35 mm
between pads under a 0.8 mm rule. DRC on one more board stopped at its
report limit of 499 clearance errors, so a part there could be missed.
A 0805 capacitor misses its 0.6 mm rule by 0.01 mm. The rules are still written
and the exit code stays 0: DRC is what fails the board.

Lesson: test a rule against the parts already chosen when it is written.

Triage: now L2 | target L2 | owner scripts/rules_gen.py | status done | note tests/test_hv_rule_at_pads.py; not judged: isolation barrier rules, which rules_gen writes after these
