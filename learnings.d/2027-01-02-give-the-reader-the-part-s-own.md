## 2027-01-02 [silk] Give the reader the part's own figures, and say which ones are missing
Two readings of 14 planted wrong words each missed two. Between them they missed three
different ones: a lid 10 mm above the board (both times), "FULL LOAD UP TO 85C AMBIENT" and
"STRIP 12 MM". The sheet held no height, no derating in warm air and no strip length, and a
reader without the fact answers `cant_tell`, which gives no warning.

The sheet now has a line for each part number from the parts' datasheet records: how high
the part stands, the air it works in, what it gives up in warm air (`derating`) and the
wire a terminal takes (`mechanical.wire`). Two fresh readings of each of the three named
the fault, with the figure. Nine harmless texts stayed quiet. The same figures also let the
reader see that the board's varistor works to 18 V and the input goes to 20 V.

A figure nobody holds is named as missing, so the reader doesn't guess one.

Lesson: when the reader answers `cant_tell`, read what it says it lacks. That is a field
the record should have.

Triage: now L2 | target L2 | owner scripts/check_words.py | status done | note tests/test_check_words.py
