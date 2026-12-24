## 2026-12-23 [usb][check] Every USB rule passed with the pair crossed

`check_usb_phy` held a USB device to its PHY's series resistors, its D+
pull-up and the USB-C resistors, but walked D+ and D- to the chip without
asking which of its pins each one reached. With an STM32's PA11 and PA12
traded, every rule still passed: the board powers up and the host never sees
it.

Lesson: a check that follows a named signal to a chip must also read the name
of the pin it lands on. Names alone do not do it: an STM32 or an ESP32 calls
its USB pins PA12 or IO20, so the chip's row has to say which one is D+. And a
few parts can swap the pair by a setting (Microchip's USB251xB hubs), so there
the crossing is a question and not an error.

Triage: now L2 | target L2 | owner scripts/check_usb_phy.py | status done | note tests/test_check_usb_phy.py; mutant usb-pair-swapped
