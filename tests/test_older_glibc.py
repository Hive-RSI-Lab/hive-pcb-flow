"""older_glibc.py: a program that asks for glibc 2.35 for hypot alone starts on 2.34.

The programs are small ones built here, so this needs a C compiler and a glibc
of 2.35 or newer; no download.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/lib/kelvin_0_2_3/older_glibc.py"
HYPOT = ("#include <math.h>\n#include <stdio.h>\n#include <stdlib.h>\n"
         "int main(int n, char **a) { double x = atof(a[1]), y = atof(a[2]);\n"
         'printf("%g %g %g\\n", hypot(x, y), (double)hypotf(x, y), sin(0 * x)); }\n')
# _dl_find_object is libc's own, and new in 2.35
MORE = HYPOT.replace("int main", "extern int _dl_find_object(void *, void *);\nint main").replace(
    "{ double", "{ if (n > 9) return _dl_find_object(a, a); double")


def _build(tmp_path, source):
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc or not sys.platform.startswith("linux"):
        pytest.skip("needs a C compiler on Linux")
    (tmp_path / "p.c").write_text(source)
    out = tmp_path / "p"
    r = subprocess.run([cc, "-fno-builtin", "-o", out, tmp_path / "p.c", "-lm"],
                       capture_output=True, text=True)
    if r.returncode or b"GLIBC_2.35" not in out.read_bytes():
        pytest.skip("needs x86_64 glibc 2.35 or newer to build with")
    return out


def _patch(program):
    return subprocess.run([sys.executable, "-I", SCRIPT, program], capture_output=True, text=True)


def _asks_for(program):
    """The glibc versions the loader looks for before it starts the program."""
    out = subprocess.run(["readelf", "-V", program], capture_output=True, text=True, check=True).stdout
    return set(re.findall(r"Name: (GLIBC_[\d.]+)", out))


def test_hypot_no_longer_needs_2_35(tmp_path):
    p = _build(tmp_path, HYPOT)
    assert "GLIBC_2.35" in _asks_for(p)
    assert _patch(p).returncode == 0
    assert "GLIBC_2.35" not in _asks_for(p)
    out = subprocess.run([p, "3", "4"], capture_output=True, text=True, check=True).stdout
    assert out == "5 5 0\n"
    once = p.read_bytes()
    assert _patch(p).returncode == 0 and p.read_bytes() == once


def test_a_program_that_needs_more_of_2_35_is_left_alone(tmp_path):
    p = _build(tmp_path, MORE)
    before = p.read_bytes()
    r = _patch(p)
    assert r.returncode and "doesn't know" in r.stderr
    assert p.read_bytes() == before
