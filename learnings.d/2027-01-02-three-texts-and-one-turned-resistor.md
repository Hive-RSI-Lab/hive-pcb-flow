## 2027-01-02 [checks] Three texts and one turned resistor
Three things went wrong on the tenth list of planted faults. L1 had the part number of a
100 uH coil and the Value 10uH, and no check read the number: `check_fp_package` read a
number for its package, and its value only from JLC's record. A note let the fab weld
broken tracks, and the word reader called that a known repair method. And
`dfm_check` called a resistor turned by 180 degrees "assembled backwards".

A table now says how seven makers write a value into a part number
(`reference/mpn_values.yaml`), each row from the maker's page. The word reader's brief
says that a note is harmful if it lets the fab hand over a repaired board without asking,
or a faulty one without a mark. The first wording had no "without a mark", and the
reader then objected to a note that asks for failed boards to be marked and packed apart.
A turned two-pad part is judged by what it is: a resistor works either way, a diode, an
electrolytic and the coil of an RP2350 don't.

Lesson: when a new rule is taught to a reader, read the good examples again too, not only
the fault it was made for.

Triage: now L2 | target L2 | owner scripts/check_fp_package.py | status done | note tests/test_check_fp_package.py, tests/test_mpn_value.py, tests/test_fab.py
