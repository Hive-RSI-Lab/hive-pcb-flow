## 2026-12-21 [kicad-cli][erc][schematic] A clean ERC says nothing about footprint links: pcb-flow projects turn KiCad's check off
Found working #1607, 2026-12-21; measured on KiCad 10.0.6. KiCad's own
footprint_link_issues check is set to ignore in every project pcb-flow
writes (board_init and schlib force it, so a symbol cache does not drown
the report). A symbol whose Footprint field names no library, a library
missing from fp-lib-table, a table row pointing at a folder that is gone,
or a footprint the library does not have, all passed ERC.

Now kc.run_erc adds a footprint_link_unresolved error per such symbol,
whatever the project's severities say. It resolves through the project's
fp-lib-table and KiCad's stock footprint libraries only, never the user's
global table, so a part that needs a library installed on one machine
(minuet-v3's PCM_Espressif ESP32 module) is flagged as not portable. It
skips empty footprints, power symbols and parts marked on_board no, and
follows sub-sheets. Over the repo's own projects, goldens and mutants it
found nothing else except one snapshot whose table points at a ../lib the
snapshot does not carry. The bench's P4 and E2E legs pass
footprint_links=False: their frozen stage fixtures are copied without
libraries and score the drawing, not the links.

Lesson: a check a project sets to ignore is not a check. When a flow
silences a KiCad check for noise, it owes its own narrower version of it.

Triage: now L2 | target L2 | owner scripts/kc.py | status done | note tests/test_kc_gate.py (footprint_link_rows names each unresolved symbol; run_erc fails on one)
