## 2026-12-28 [gates][toolchain] A stranger's process name stopped an erc gate
PCB-0015-B, 2026-12-28. gate.py --gate erc and --gate sim_due both ended in exit 2
with "UnicodeDecodeError: can't decode byte 0xd0 in position 23". Nothing was wrong
with the board. kc.run_watched reads /proc/*/stat to see whether kicad-cli is still
working, and that covers every process on the machine. The kernel cuts a process
name at 15 bytes. Somebody else's process had a name in Cyrillic, two bytes a
letter, so the cut fell inside a letter and the line was no longer UTF-8.

It looks random: the gate passes again as soon as that process ends.

kc.py and lib/loadlib.py now read the line with errors="replace". design_bench.py
didn't crash, because UnicodeDecodeError is a ValueError and it catches those, but
it left that process and its children out of the tree. It reads the same way now.

Lesson: text from /proc isn't always UTF-8. Read it as bytes, or with
errors="replace".

Triage: now L2 | target L2 | owner scripts/kc.py | status done | note tests/test_kc_watchdog.py (a process with a cut-off name, all three readers)
