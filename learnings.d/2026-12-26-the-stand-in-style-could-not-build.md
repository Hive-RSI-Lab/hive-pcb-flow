## 2026-12-26 [docs][report] The stand-in style could not build a guide
Found working #2278, 2026-12-26. `bin/house-style-fallback` was cut down to the
commands report_gen writes. An owner's guide uses the whole house style, so on
a machine without the pdf-material-builder skill it stopped at the first
missing one, `\titleclass`, and more were missing behind it. No test built a
guide with the stand-in, and report_gen's own documents built fine.

The stand-in now has every command, environment, colour, page style and diagram
style of the real one. A test builds a guide that uses each block, and another
compares the two lists wherever the real style is installed.

Lesson: when a small file stands in for a bigger one, test it against the
bigger one's full list, not against the one caller it was written for.

Triage: now L2 | target L2 | owner bin/house-style-fallback/housestyle.sty | status done | note tests/test_house_style_fallback.py
