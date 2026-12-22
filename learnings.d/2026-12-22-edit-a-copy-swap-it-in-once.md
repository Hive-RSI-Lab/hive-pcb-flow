## 2026-12-22 [route_cleanup][kc][signal] Edit a copy; swap it in once it is judged
`route_cleanup` edited the board in place and put it back when DRC or an error said so. That was
wrong three times over. SIGTERM (an outer `timeout`) ends Python with no `except` and no
`finally`. With a handler that raises, the board was put back, but kicad-cli runs in its own
session, lived on, and saved the edited board over it 0.3-3 s later (6 of 6 stops during a
refill). And the backup file beside the board was swept up by `git add` and same-name globs. Now
every edit, refill and DRC runs on a copy in a temp folder and one `os.replace` puts the judged
board in: nothing to put back. `kc.run_watched` also kills KiCad's process group when an
exception ends the wait, for every tool that lets KiCad save.

Triage: now L2 | target L2 | owner scripts/route_cleanup.py | status done | note tests/test_route_cleanup.py test_a_run_that_stops_halfway_leaves_the_board_as_it_was; tests/test_kc_watchdog.py test_an_interrupted_wait_ends_the_run_too
