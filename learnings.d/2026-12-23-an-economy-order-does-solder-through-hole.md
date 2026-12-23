## 2026-12-23 [dfm][assembly] An economy order does solder through-hole parts
Found going through the hits of the #1602 warnings on 23 saved boards one by
one: 41 hits, 14 of them false. All 11 dfm_tht_unowned hits were false. The
rule took "economy PCBA" to mean SMT-only, and so did two boards' own papers,
but JLC's PCBA capabilities page (read 2026-12-23) says through-hole assembly
is "available under both the Economic and Standard PCBA". Six of the 11 were
USB sockets with SMD contacts and through-hole shell legs, which JLC lists as
SMT-process parts. The 3 dfm_tht_solid_pour hits were a joint to 22 mm2 of
copper, too little to cool it, and two solid joints the board had chosen on
purpose but written only in a comment in constraints.json. All 27
dfm_tht_heavy_pour hits stood.

Now dfm_tht_unowned needs a paper that says SMT-only and skips placed parts
with SMD pads of their own, and dfm_tht_solid_pour has the same 100 mm2 floor
as dfm_tht_heavy_pour. Both pour warnings say where to write that a solid
joint is on purpose; a comment in constraints.json is still not read. The
floor stays at 100 mm2: the joined pieces were 22 mm2 or 150 mm2 and up, and
a rough heat model puts 100 mm2 at half or more of an endless plane's cooling.

Lesson: check what a fab's tier does on the fab's own page before a rule reads
a tier's name as a limit.

Triage: now L2 | target L2 | owner scripts/lib/tht_solder.py | status done | note tests/test_tht_solder.py (an economy order, shell legs and a small pour are quiet)
