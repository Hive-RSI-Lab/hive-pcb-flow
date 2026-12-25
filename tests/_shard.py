"""`bin/hwde test --shard K/N`: part K of N of the suite, so CI runs the parts side by side.

A test's part comes from a checksum of its name, so a new test lands in one with no list to
keep; the cases of a parametrized test are dealt out in turn, and a file in WHOLE stays in
one part. With `--shard-record FILE` each
part writes what it collected and what it kept, and `python3 tests/_shard.py N FILE...` (CI's
last job) fails unless the N parts saw the same suite and between them kept every test once.
"""
from __future__ import annotations

import hashlib
import json
import sys
import zlib
from collections import Counter
from pathlib import Path

# Files whose tests share a set-up of 8 s or more (a module or session fixture): split up, every
# part would do it again. Only speed hangs on this list.
WHOLE = {
    "tests/test_constraints_consumer_keys.py",
    "tests/test_sim_blocks.py",
    "tests/test_strength.py",
}


def parse(text: str) -> tuple[int, int]:
    k, _, n = text.partition("/")
    if not (k.isdecimal() and n.isdecimal() and 1 <= int(k) <= int(n)):
        raise ValueError(f"--shard {text}: want K/N with 1 <= K <= N, e.g. 2/8")
    return int(k), int(n)


def part_of(nodeids: list[str], n: int) -> list[int]:
    """The part, 1 to n, of each test of the suite."""
    seen: Counter[str] = Counter()
    out = []
    for nodeid in nodeids:
        file = nodeid.split("::")[0]
        name = file if file in WHOLE else nodeid.split("[")[0]
        out.append((zlib.crc32(name.encode()) + seen[name]) % n + 1)
        if file not in WHOLE:
            seen[name] += 1
    return out


def add_options(parser) -> None:
    parser.addoption("--shard", metavar="K/N", help="run part K of N of the suite")
    parser.addoption("--shard-record", metavar="FILE", help="write what this part collected and kept")


def register(config) -> None:
    import pytest

    if not config.getoption("--shard"):
        if config.getoption("--shard-record"):
            raise pytest.UsageError("--shard-record needs --shard")
        return
    try:
        k, n = parse(config.getoption("--shard"))
    except ValueError as e:
        raise pytest.UsageError(str(e)) from None
    record = config.getoption("--shard-record")

    class Shard:
        @pytest.hookimpl(trylast=True)  # after -m and -k: the parts split what is left to run
        def pytest_collection_modifyitems(self, config, items):
            ids = [i.nodeid for i in items]
            parts = part_of(ids, n)
            keep = [i for i, p in zip(items, parts) if p == k]
            drop = [i for i, p in zip(items, parts) if p != k]
            if record:
                suite = hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()
                Path(record).write_text(json.dumps(
                    {"part": k, "of": n, "suite": suite, "total": len(ids), "kept": [i.nodeid for i in keep]}))
            if drop:
                config.hook.pytest_deselected(items=drop)
                items[:] = keep

    config.pluginmanager.register(Shard(), "hwde-shard")


def problems(n: int, records: list[dict]) -> list[str]:
    """Why these records are not one whole suite run in n parts; empty when they are."""
    out = []
    got = sorted(r["part"] for r in records)
    if got != list(range(1, n + 1)) or any(r["of"] != n for r in records):
        out.append(f"want parts 1 to {n}, got {[(r['part'], r['of']) for r in records]}")
    if len({r["suite"] for r in records}) > 1:
        out.append(f"the parts collected different suites: {[(r['part'], r['total']) for r in records]}")
    kept = Counter(t for r in records for t in r["kept"])
    twice = sorted(t for t, c in kept.items() if c > 1)
    if twice:
        out.append(f"{len(twice)} tests ran in more than one part, e.g. {twice[:3]}")
    total = max((r["total"] for r in records), default=0)
    if not total or len(kept) != total:
        out.append(f"the parts kept {len(kept)} tests of {total}")
    return out


def main(argv: list[str]) -> int:
    n, records = int(argv[0]), [json.loads(Path(p).read_text()) for p in argv[1:]]
    bad = problems(n, records)
    for line in bad:
        print(f"::error title=shards::{line}")
    if not bad:
        print(f"{records[0]['total']} tests, each in one of {n} parts: "
              + ", ".join(str(len(r["kept"])) for r in sorted(records, key=lambda r: r["part"])))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
