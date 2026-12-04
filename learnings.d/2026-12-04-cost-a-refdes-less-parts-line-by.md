## 2026-12-04 [bench][e2e][cost][parts] Cost a refdes-less parts line by its symbols' LCSC field, not as an empty BOM
Found closing #1768, branch a972f/cost-netlist-refs, 2026-12-04.
The sourcer's brief asks for one parts.json line per distinct part (lcsc,
mpn, price_breaks) and no refdes, the shape bom_cpl binds to the board by
its LCSC field. The bench's cost check counted a line by its `refs` (or
`refdes`) only, so a run that followed its brief had no costed line, and
cost:bom scored 0 with the note "no priced BOM line". That is 35 points of
the composite lost for a correct parts.json.

The fix: e2elib.check_cost now takes the parsed netlist (bench.py parses
it with fields=True). A line with no refs counts the symbols whose LCSC
field (`LCSC Part`, `LCSC`, `LCSC Part #`, the names bom_cpl.is_lcsc_field
reads) carries its lcsc, else those whose MPN field, or Value, is its mpn.
A ref that another line names is not counted twice. A line that matches no
symbol is counted at its `qty_per_board` (1 when it has none) and listed
in `unmatched` on the check and in the bom facts, so a reader sees which
counts were guessed. Explicit refs still win. The ldo_3v3 baseline's cost
is unchanged (0.258, $1.0452).

Where else it applies: any checker that reads an agent-written file must
accept every shape the agent's own brief asks for. When a brief and a
checker disagree, a run that follows the brief should not score 0.

Triage: now L2 | target L2 | owner scripts/lib/e2elib.py | status done | note check_cost binds by netlist fields; tests/test_bench_e2e.py::test_cost_takes_ref_counts_from_the_netlist_when_parts_name_no_refdes
