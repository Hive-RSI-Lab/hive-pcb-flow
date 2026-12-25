## 2026-12-25 [fab][gates][skill] A serious review finding did not stop the order files
Found working #2257, 2026-12-25. A design review rated a flash driver's LED
current loop unstable. Nothing recorded whether it was fixed, so eleven days
later the order files were made with it still open.

Now fab_export writes no upload zip while a finding of severity error,
blocker or major has no answer (disposition and how), or a review file has no
readable findings list.

Lesson: a finding a script can't see as closed has to count as open.

Triage: now L2 | target L2 | owner scripts/fab_export.py | status done | note tests/test_fab_stale.py (an unanswered error refuses the zip; the same finding answered does not)
