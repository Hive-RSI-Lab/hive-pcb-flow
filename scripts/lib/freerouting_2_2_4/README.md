# Freerouting 2.2.4, two classes patched

`app/freerouting/board/BasicBoard.java` and `app/freerouting/Freerouting.java`
are Freerouting's files at tag v2.2.4 (commit 20f1a72), each with one change
below, and the `.class` files next to them are those files compiled.
`routelib.build_fr_cmd` puts this folder ahead of `freerouting-2.2.4.jar` on the
classpath, so the jar itself stays the upstream one. Freerouting is GPL-3.0
(https://github.com/freerouting/freerouting); these files are under its licence,
not the module's MIT (NOTICE).

## BasicBoard: normalize_traces bounded (#477, #657, #665)

**The defect.** A routed trace that lies along a fixed wire of its own net and
ends at a corner or interior point of it can't split the fixed wire (deletion is
forbidden), so `PolylineTrace.split` splits the routed trace, `normalize`
recombines it, and the top-level call reports a change on every pass. The loop
never ends and the router logs nothing. `route_escape`'s stubs (#477) and locked
tracks with a near-axis jog (#657, #665) both trigger it; which boards do depends
on where the routes happen to land, so a check of the DSN can't predict it.
`tests/fixtures/freerouting/stub_overlap.dsn` is a one-net repro.

**The change.** After 50 passes the loop stops, logs a line starting
`pcb-flow: normalize_traces stopped`, and leaves the traces as they are. Runs that
never reach 50 passes don't change.

## Freerouting: the CLI ends a timed-out job and writes its SES (#1565)

**The defect.** The CLI waits for the job to reach COMPLETED or TERMINATED,
checking every 500 ms, and writes the SES only on COMPLETED. At
`--router.job_timeout` the router stops, the job turns COMPLETED, and the
scheduler's monitor thread turns it TIMED_OUT on its next 1 s tick. A check that
misses that window waits for ever with no SES written: about 1 run in 4, until
`run_freerouting`'s hard kill.

**The change.** The wait also ends on TIMED_OUT and CANCELLED, and a TIMED_OUT
job's output (the board as the last pass left it, what a COMPLETED write saves)
is written too, with a log line starting `pcb-flow: saved the output file after
the job timed out`. This is what upstream did in edcecf3 (2.4.1). Jobs that end
COMPLETED don't change.

## Remove them

when the tools move to a later Freerouting: 2.5.0 has `MAX_NORMALIZE_ITERATIONS`
and the CLI fix, and `build_fr_cmd` only overlays the 2.2.4 jar.

## Rebuild

With a JDK 25, from this folder, the jar copied in for the build only; only the
two `.class` files are kept:

    javac -implicit:none -nowarn -proc:none -sourcepath /nonexistent \
      -cp freerouting-2.2.4.jar -d . app/freerouting/board/BasicBoard.java \
      app/freerouting/Freerouting.java

Check that `javap -p` lists the same members as the jar's class, so only the
method bodies changed.
