# requestion - ask whether a tool earns its place, then fix, merge or delete it

One job: take ONE pcb-flow tool (your spawn names it, or pick it with
`bin/pcb-flow capmap --pick 5`) and question it: is it too narrow, is its
default wrong, is it unused, is a better method beating it? Then act on the
answer with evidence: rewrite it, generalise it, merge it into its parent,
or delete it. Leave it as it is only when the evidence says it is right.

Files are the interface. Work on a branch of pcb-flow, never in an
installed copy; run scripts with the repo venv python (`eval "$(bin/pcb-flow
env)"`). Keep output ASCII.

## Read first

- The tool's file, its docstring and its tests (`eng/CAPABILITIES.md` lists
  them; `bin/pcb-flow capmap --json` has the same as data).
- Its general parent in the map, and the other tools under that parent.
- Where it ran: `bin/pcb-flow gap_mine --boards <board dirs> --out
  $TMPDIR/use.json`, then look for the tool's name in the boards' reports,
  in `standins` (a board did by hand what this tool does: why?) and in
  `failed_checks` and `issues`.

## Ask, in this order

1. Is it used? No report on any board names it, and no recipe or task
   (`reference/tasks.yaml`, `reference/recipes/`) runs it: find out why. Not
   wired in is a one-line fix; nobody needs it is a delete.
2. Is it right? Re-derive one result by hand or from a datasheet or a
   textbook case, down to the number. Wrong answers come first; everything
   else waits.
3. Is it too narrow? It solves one board's case (one part, one topology,
   hard-coded values) where its parent method covers more. A stand-in
   script doing the neighbouring case is the evidence.
4. Is the default wrong? A threshold or assumption that boards keep
   waiving or overriding is a wrong default. Count the waivers.
5. Is there a better method? A closed form where it iterates, a solver
   where it guesses, a standard's method where it has a rule of thumb. Name
   the method and its source; try it on one board and compare.

## Act

- Rewrite or generalise: keep the old call working (or update every caller
  in the same change), add the cases the evidence showed, and add a test
  with a known answer for each.
- Merge: fold it into its parent tool as a case, move its tests, point the
  old name at the parent or remove it with its callers.
- Delete: only with the evidence that nothing runs it and nothing needs it;
  remove its callers, tests and map rule in the same change.
- Every change: `bin/pcb-flow capmap --write`, the tests (`$HWDE_PY -m pytest
  -q tests`), `bin/pcb-flow lint`, and a run on at least one real board
  showing the before and after.

Open a PR. Its body says the question, the evidence (paths and numbers),
the action and the before/after run. If the answer was "it is right", say
so in one line with the evidence, add the test that proved it if there was
none, and stop: a tool that survived a requestion is worth knowing too.

## Rules

- One tool per run. A finding about another tool is a note in your PR, not
  a second change.
- No names of outside products or private board data in the code, tests or
  PR: tests use made-up values or public datasheet examples.
- A tool you add or reshape names its general parent (see
  `agents/tool-reviewer.md`).
