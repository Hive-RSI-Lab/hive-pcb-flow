## 2026-12-24 [checks][netlist][ratings] A check that could not read a pin passed the board without a word
Forty faults were planted before layout in three clean designs and only the
scripts were run. 22 were named, 4 misled and 14 were missed. Five of the gaps
had one shape: the check knew the rule but could not read this part's spelling
of it, and said nothing.

- An open enable pin passed because the check kept its own short list of names
  (#2231). It now reads the shared one in pin_contracts.
- One 5.1k on both CC pins of a USB-C socket passed (#2232).
- KiCad's own op-amp symbols name no output pin, so 40 of the 119 base symbols
  in its library that have a clear answer were read as no op-amp at all (#2233).
  Pins are now paired by the symbol's units, and a known op-amp that still
  cannot be read is listed as skipped.
- A record said 42 V beside a quoted line that says 30 V, and validated (#2234).
  Held to their own quotes, the 167 library records gave three misses: two
  quotes cut short with "..." and one minimum the datasheet does not print
  (ES9018K2M, -0.3 V on its supplies).
- Two nets with no stated voltage held each other at the board's highest rail,
  or did not, by the order of the parts in the file (#2235). The false 13.2 V
  on a 3.3 V UART came and went between copies of one board.
- The first fix for that also ran where a capacitor's rating is judged, and
  there it was wrong: a gate pulled up to 21 V with a transistor below it read
  as exactly 21 V, so the capacitor across it seemed to hold 0 V. No test saw
  it. Old and new output side by side on the pinned boards did.

Lesson: when a check meets a known part it cannot read, it lists the part. And
when a result is settled by passes over a table, test every order of the table.
After a change to a check, read every line that differs on the pinned boards,
also the ones that look better.

Triage: now L2 | target L2 | owner scripts/lib/signal_limits.py, scripts/check_ratings.py, scripts/datasheet_extract.py | status done | note tests/test_opamp_pins.py, tests/test_check_ratings.py and tests/test_parts.py hold each case
