import cProfile, pstats, runpy, signal, sys, threading, time, os
tree, sch, out, secs, rep = sys.argv[1:6]
sys.path[:0] = [tree + "/scripts", tree + "/scripts/lib"]
sys.argv = [tree + "/scripts/schem_layout.py", "--sch", sch, "--out-dir", out]
pr = cProfile.Profile(); t0 = time.time()
def stop(*a): raise KeyboardInterrupt
signal.signal(signal.SIGALRM, stop); signal.alarm(int(secs))
pr.enable()
try: runpy.run_path(sys.argv[0], run_name="__main__")
except BaseException as e: end = repr(e)[:200]
else: end = "ok"
pr.disable()
with open(rep, "w") as f:
    print("end", end, "wall", round(time.time() - t0), file=f)
    s = pstats.Stats(pr, stream=f).strip_dirs(); s.sort_stats("cumulative").print_stats(38); s.sort_stats("tottime").print_stats(14)
