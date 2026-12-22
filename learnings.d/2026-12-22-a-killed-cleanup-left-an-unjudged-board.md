## 2026-12-22 [route_cleanup][checklib][signal] `finally` does not run on SIGTERM
`route_cleanup` edits the board and then lets DRC judge it; its `except` put the board back on
an error. An outer `timeout` sends SIGTERM, and Python then ends with no `except` and no
`finally`, so the edited board stayed on disk with nothing having checked it. A step that writes
first and checks after belongs inside `checklib.term_raises()` (SIGTERM becomes SystemExit), and
keeps the old file on disk, not in memory: a kill -9 leaves no chance to write it back.
