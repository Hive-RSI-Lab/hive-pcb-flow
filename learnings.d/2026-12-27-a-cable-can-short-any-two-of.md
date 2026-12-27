## 2026-12-27 [pcb][protection] A cable can short any two of its pins
#1595 item 2. The first PD trigger board ran both USB-C CC lines straight to a
controller whose CC pins stand 8 V, beside a VBUS that goes to 20 V. Every pin was
within its rating in normal use, so no check spoke. Revision B added a clamp.

check_ratings now errors `harness_short_unprotected` when a chip input meets a
connector pin with no resistor or clamp between, and the highest voltage on
another pin of that connector is over the input's absolute maximum. On our 24
boards with a layout it raises those two CC pins and nothing else. Three pins that
sit on a supply rail were raised at first and are now only listed: a resistor at
one input doesn't save a rail.

Lesson: rate a connector's input for its neighbours' volts, not for its own.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_1595.py, mutant harness-short-unprotected
