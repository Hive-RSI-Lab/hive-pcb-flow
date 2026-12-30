## 2026-12-30 [pcb][checks] A correct -12 V pin read as the wrong voltage

check_pinouts allowed `0.05 * want` volts of error. For a -12 V pin that is
-0.6 V, and no difference is smaller than that, so a header row with a
negative supply would have failed every correct board. No row had one until
the Eurorack power header was added.

Lesson: a tolerance is a fraction of the size of the wanted value, so take its
absolute value. Test each new row with the right wiring as well as the wrong.

Triage: now L2 | target L2 | owner scripts/check_pinouts.py | status done | note tests/test_check_pinouts.py
