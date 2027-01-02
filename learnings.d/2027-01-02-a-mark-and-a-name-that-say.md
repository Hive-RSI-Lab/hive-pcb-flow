## 2027-01-02 [checks] A mark and a name that say the wrong thing
Two faults were planted on a finished board. The square pad of a converter module went
from pin 1 to pin 3. The board's own names for its two copper layers were swapped, so the
front's Gerber came out as `board-Bottom.gtl`. Every check passed both.

`check_fp_geometry` read a footprint's square pad only to compare it with KiCad's stock
footprint, and the module has none. It now asks for the square pad at pin 1 by itself
(`fp_square_pad_not_pin1`). On 588 boards 1243 parts have it there, and one has it on pad
40. `geom` read the layers' own names and no check looked at what they say.
`lib/file_settings.py` does now (`layer_name_wrong_side`).

Lesson: a mark people go by needs a check of its own, also where no reference drawing says
what it should be.

Triage: now L2 | target L2 | owner scripts/check_fp_geometry.py | status done | note tests/test_fp_geometry.py, tests/test_dfm_file_settings.py
