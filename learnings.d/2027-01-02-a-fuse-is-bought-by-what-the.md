## 2027-01-02 [rating] A fuse is bought by what the board says, and nobody read that
On a test board the input fuse was swapped for the 12 V part and the surge clamp for the 14 V
part, on a 15 to 20 V input. KiCad said the part number wasn't the circuit's. No check said the
voltage was too low. `check_ratings` held a capacitor's rating field against its line, and
nothing else's.

It now holds a fuse's field against the larger of its two lines, and a varistor's or TVS's
against the volts across it (`series_field_findings`). Both planted parts get an error.

None of the 15 fuses and 39 clamps on 32 real boards has such a field. Our fuses say it in the
Value ("PTC 750mA 16V"), so that is read too. A clamp's Value isn't: the volts there may be
those it clamps at. No finding changed on the 29 real and pinned boards that have parts records.

Lesson: after a new rule stays silent on every board, count how many parts it could have spoken
about. None means the silence proves nothing.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings.py
