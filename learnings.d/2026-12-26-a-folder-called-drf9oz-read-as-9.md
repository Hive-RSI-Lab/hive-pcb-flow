## 2026-12-26 [order_submit][check] A folder called Drf9OZ read as 9 oz copper

`order_submit --api` refuses when an order note names heavier copper than the
stackup. It searched whole notes for "N oz", and two of its own notes hold a full
file path. One test run got the random folder `hwde-test-Drf9OZ`, so a 1 oz board was
refused for "9 oz" and `main` went red on a change to the simulator. A board kept in a
folder like `x_2oz` would have been refused the same way.

Lesson: a check that searches text for a number must take file paths out first. When
a test goes red on a change that can't reach it, read the names in the log before
running it again: a random folder name can be the cause.

Triage: now L2 | target L2 | owner scripts/order_submit.py | status done | note tests/test_jlcapi.py runs a board from two such folders and keeps eight real notes beside a path refused
