## 2027-01-02 [words] A limit no record held
A test board was told in print that each rail takes modules with up to 10000 uF. Its converters
start into 680 uF, or 330 uF when they make -12 V. The fresh reader of `check_words` answered
"can't tell", and was right to: the datasheets print the limit on page 1, and no record held it.

Records now have `max_load_capacitance`, one entry for each output voltage, and the sheet says it.
Read twice with it, the print was called harmful both times, with 680 and 330 uF in the reason.
Nine harmless prints and the untouched board were read with the same records.

On the same list `setting_not_usual` named a board for Gerbers with 5 decimals. The last digit is
then 10 nm, so both 5 and 6 pass.

Lesson: when the reader says it can't tell, look up which figure it asked for and put that in the
parts' records. Don't tell it to guess.

Triage: now L2 | target L2 | owner scripts/check_words.py | status done | note tests/test_check_words.py tests/test_dfm_file_settings.py
