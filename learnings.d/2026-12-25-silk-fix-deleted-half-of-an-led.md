## 2026-12-25 [layout] silk_fix deleted half of an LED's polarity mark and reported pass
A newcomer's first board (#2248): DRC named one of an LED's two cathode
chamfers in a silk_over_copper finding, silk_fix deleted that stroke, and DRC
came back clean, so it reported pass. The stroke that was left read as a mark
at the other end, and verify failed later with "polarity mark is on the wrong
end".

Now silk_fix reads each part's mark with check_silk's rule before it deletes
a stroke. If the reading would change, the stroke stays, is listed in `left`,
and its DRC finding stays too. The marks are read again after the last pass.
An LED whose cathode pad is only guessed is held to the end its mark points
at now.

Lesson: a fixer that deletes something to clear one check has to run the
checks that read the thing it deletes, not only the one it was sent to clear.

Triage: now L2 | target L2 | owner scripts/silk_fix.py | status done | note tests/test_silk_fix_marks.py
