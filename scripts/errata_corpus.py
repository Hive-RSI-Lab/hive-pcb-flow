#!/usr/bin/env python
"""errata_corpus.py - does hwde catch on rev A what the designer fixed in rev B?

The manifest is reference/errata_corpus.yaml: public boards whose next
revision fixed a defect the first one shipped with, each defect quoted from
the designer's errata. A defect with a `catch` names the hwde check and the
finding that is it; this script runs that check on rev A, where the finding
must be, and on rev B, where it must be gone (a check that also fires on the
fixed board isn't seeing the defect). The table goes to docs/errata-corpus.md.

    errata_corpus.py fetch [ID...]   sparse clones at the pinned commit
    errata_corpus.py run   [ID...]   run each catch on rev A and rev B
    errata_corpus.py sweep ID...     every check on rev A and rev B, blind
    (a sealed round's boards only with --sealed N; every holdout
    board, sealed or not, from the holdout cache, --sealed-cache)
    errata_corpus.py table           write docs/errata-corpus.md
    errata_corpus.py score [ID...]   each holdout defect against what its
    sweep saw go on rev B (saved sweep.json only, nothing is run)

Two sets. `boards:` is the training set: most of its catches were written
from the defects they catch, so its count is how well the checks fit what
they were built from. `holdout:` is boards no rule was written from: each is
swept (every check, both revisions) with the flow as it stood, before anyone
reads its findings against its errata, and each defect keeps that first
judgement as `blind:` for good. A rule written later may still catch a
holdout defect (its `verdict` moves, the rule named in `caught_by`), but only
`blind` says how the flow does on a board it has never seen; and a rule
seeded from a holdout defect moves that board to `boards:`.

--cache DIR (default ~/.cache/hwde-errata-corpus, or HWDE_ERRATA_CACHE). Nothing
is fetched into this repo. Checks run here (RUNNERS), each with an empty
constraints file, what hwde reads before anyone has written one:
netlist_audit on the schematic, check_mate_pins and check_current on the
board, check_straps on the board with the netlist kicad-cli exports from the
schematic, check_connector_fit, check_silk and check_esd on the board (no
parts/, so check_esd reads no victim's abs max), check_ratings on the board
(each pin rated from hwde's library extractions by its LCSC number, then
from the set's batch readings when abs_max_batch.py has made them, rails
from net names: no parts/ and no power tree), check_pinouts on the
schematic, check_bom_sync on the board with --live (the package of each LCSC part
comes from JLC's record, as nothing in the foreign tree holds it),
check_fp_package on the board with --live (each part's package from JLC's
record of its LCSC/JLC number or of the exact part its MPN names), fp_verify's
board mode (pad numbering of each placed footprint against the record its LCSC
number or MPN finds in the set's land_batch.py readings, else hwde's
extractions), check_thermal on the board
(the power ICs thermal_parts.yaml knows), and dfm's shipped-CPL check on the
CPL a revision published (its `cpl:`, the file the designer sent the
assembler), with that CPL's LCSC models fetched live into the cache beside a
copy of it. check_courtyard, check_antenna and check_converter run on the
board (check_converter with reference/converter_limits.yaml, rails from net
names and feedback dividers), and check_body_clash and check_model_fit on
the board with KIPRJMOD at the revision's own board folder, so
${KIPRJMOD} models resolve as in KiCad (check_body_clash also gets the
checkout's *.3dshapes folders as --model-dir, and no --parts). A catch
for another script is reported as not run. A board
older than KiCad 8 (KiCad 5's `module` footprints, which geom doesn't read,
or KiCad 6/7's `fp_text reference`, which placelib reads no reference from,
#1123) is first brought to the current format by `kicad-cli pcb upgrade` on a copy in the run
dir, as intake does to every board; the board checks read that copy.

A revision whose schematic holds IMPORTED symbols (a library KiCad's importer
named "<stem>-<format>-import", from Eagle and the like) is first retyped by
lib_pin_types, as the flow does to an imported schematic (#1494): the checks
read a copy of the checkout in the run dir with those sheets' lib_symbols
retyped. A revision drawn in KiCad is read as it is.

A catch may give `constraints: {rev_a: {...}, rev_b: {...}}`: what that
revision's constraints.json would say, written in place of the empty file
(a defect only a stated fact can show, such as the mate a cable goes to; its
verdict is caught_with_constraints).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
MANIFEST = ROOT / "reference" / "errata_corpus.yaml"
DOC = ROOT / "docs" / "errata-corpus.md"
VERDICTS = {"caught", "caught_with_constraints", "missed", "not_static", "not_pinnable"}
BLIND = {"caught", "missed", "not_static"}
# A defect no commit of its repo holds (rev A's files carry the fix in every
# one), so no check can ever be scored on it: out of the denominator, with the
# count it would have made kept beside the new one (#1498).
LEFT_OUT = "not_pinnable"


def cache_root(arg: str | None) -> Path:
    c = Path(arg or os.environ.get("HWDE_ERRATA_CACHE")
             or Path.home() / ".cache" / "hwde-errata-corpus").resolve()
    if c == ROOT or ROOT in c.parents:
        raise SystemExit(f"cache {c} is inside the repo")
    return c


def sealed_cache_root(arg: str | None, cache: Path) -> Path:
    """The holdout cache: where every holdout board's checkouts, sweep
    reports and part sets live, sealed rounds and the manifest's
    `holdout:` rounds alike. It sits apart from the training cache, so a
    builder who globs that cache's `repos/` or `runs/` reaches training
    boards only (default ~/.cache/hwde-holdout, or HWDE_HOLDOUT_CACHE)."""
    c = Path(arg or os.environ.get("HWDE_HOLDOUT_CACHE")
             or Path.home() / ".cache" / "hwde-holdout").resolve()
    if c == ROOT or ROOT in c.parents:
        raise SystemExit(f"sealed cache {c} is inside the repo")
    if c == cache or cache in c.parents or c in cache.parents:
        raise SystemExit(f"sealed cache {c} overlaps the training cache {cache}")
    return c


def sealed_in(cache: Path, ids) -> int:
    """How many of the boards `ids` names have a checkout or a report in
    `cache` (a count, never the ids)."""
    names = {p.name.split("@")[0] for d in ("repos", "runs")
             if (cache / d).is_dir() for p in (cache / d).iterdir()}
    return len(names & set(ids))


def holdout_sets_in(cache: Path) -> int:
    """How many holdout rounds' part sets (`abs-max/round-N`,
    `land/round-N`) sit in `cache`: the parts of holdout boards."""
    return sum(1 for d in ("abs-max", "land") if (cache / d).is_dir()
               for p in (cache / d).iterdir() if p.name.startswith("round-"))


def guard_training_cache(cache: Path, ids) -> None:
    """Refuse to work from a training cache that holds a holdout board.

    `ids` is every holdout board (holdout_rounds), sealed or not. A
    checkout or report made before the holdout had its own cache (or from a
    branch older than that) still sits where a builder's glob of `runs/`
    reaches it, and its hits can seed a rule; every command stops on it,
    and on a holdout round's part set, until a scorer moves it to the
    holdout cache."""
    n, s = sealed_in(cache, ids), holdout_sets_in(cache)
    if n or s:
        what = " and ".join([f"{n} holdout board(s)"] * bool(n)
                            + [f"{s} holdout part set(s)"] * bool(s))
        raise SystemExit(f"{what} in the training cache {cache}; a scorer "
                         "moves them to the holdout cache (see \"A new "
                         "holdout round\"); builders don't open them")


def sealed_rounds(path: Path = MANIFEST) -> dict[str, int]:
    """Board id -> round, for every board of a sealed round."""
    out = {}
    for n, f in sealed_files(path).items():
        for b in yaml.safe_load(f.read_text(encoding="utf-8")).get("holdout") or []:
            out[b["id"]] = n
    return out


def holdout_rounds(path: Path = MANIFEST) -> dict[str, int]:
    """Board id -> round, for every holdout board: the manifest's
    `holdout:` section (rounds read and frozen) and every sealed round.
    All of them live in the holdout cache and none in the training cache,
    so a glob over the training cache sees training boards only."""
    out = {b["id"]: (b.get("swept") or {}).get("round") for b in
           yaml.safe_load(path.read_text(encoding="utf-8")).get("holdout") or []}
    out.update(sealed_rounds(path))
    return out


def sealed_files(path: Path = MANIFEST) -> dict[int, Path]:
    """Sealed holdout rounds: `holdout/round-N.yaml` at the repo's top.

    The folder sits outside `reference/` and `docs/`, so a grep there for a
    part or a check doesn't reach a sealed defect.

    A round stays in its own file while its defects are unread by rule
    builders; builders open nothing under `holdout/` (see "A new holdout
    round"). Unsealing a round moves its boards into the manifest."""
    out = {}
    for f in sorted((path.parent.parent / "holdout").glob("round-*.yaml")):
        m = re.fullmatch(r"round-(\d+)\.yaml", f.name)
        if m:
            out[int(m.group(1))] = f
    return out


def _raw(path: Path, section: str) -> list[dict]:
    """A section of the manifest, plus every sealed round for `holdout`."""
    boards = list(yaml.safe_load(path.read_text(encoding="utf-8")).get(section) or [])
    if section != "holdout":
        return boards
    for n, f in sealed_files(path).items():
        sealed = yaml.safe_load(f.read_text(encoding="utf-8")).get("holdout") or []
        for b in sealed:
            r = (b.get("swept") or {}).get("round")
            if r != n:
                raise SystemExit(f"{b.get('id')}: in {f.name} but swept round {r}")
        boards += sealed
    return boards


def load(path: Path = MANIFEST, section: str = "boards") -> list[dict]:
    """One set of the manifest: `boards` (training) or `holdout`, the
    holdout including the sealed rounds under `holdout/`."""
    boards = _raw(path, section)
    for b in boards:
        for r in ("rev_a", "rev_b"):
            if r in b and "commit" in b[r] and len(str(b[r]["commit"])) != 40:
                raise SystemExit(f"{b['id']} {r}: commit must be a full sha")
        if section == "holdout":
            sw = b.get("swept") or {}
            if len(str(sw.get("flow", ""))) != 40 or not sw.get("date") \
                    or not isinstance(sw.get("round"), int) or sw["round"] < 1:
                raise SystemExit(f"{b['id']}: a holdout board needs swept: "
                                 f"{{flow: SHA, date, round: N}}")
        for d in b["defects"]:
            if d.get("verdict") not in VERDICTS:
                raise SystemExit(f"{d['id']}: verdict not one of {sorted(VERDICTS)}")
            if d["verdict"] == "caught" and not d.get("catch"):
                raise SystemExit(f"{d['id']}: caught with no catch")
            if d["verdict"] == "missed" and not d.get("follow_up"):
                raise SystemExit(f"{d['id']}: a miss needs a follow_up")
            if d["verdict"] == LEFT_OUT:
                if section == "holdout":
                    raise SystemExit(f"{d['id']}: {LEFT_OUT} is for the training "
                                     "set; a holdout defect keeps its blind count")
                if not d.get("note"):
                    raise SystemExit(f"{d['id']}: {LEFT_OUT} needs a note with "
                                     "the commits that hold the fix")
            if section == "holdout":
                if d.get("blind") not in BLIND:
                    raise SystemExit(f"{d['id']}: blind not one of {sorted(BLIND)}")
                if d["verdict"] == "caught" and d["blind"] != "caught" \
                        and not d.get("caught_by"):
                    raise SystemExit(f"{d['id']}: caught after the sweep needs caught_by")
    return boards


def repo_key(url: str) -> str:
    """A repository URL reduced to host/owner/repo, so the same repository
    written with or without a scheme, www, .git, a trailing slash or a
    /tree/... path compares equal."""
    u = re.sub(r"^[a-z+]+://", "", url.strip().lower())
    u = re.sub(r"^(www\.|git@)", "", u).replace(":", "/", 1) if u.startswith("git@") \
        else re.sub(r"^www\.", "", u)
    parts = [x for x in u.split("/") if x][:3]
    if parts:
        parts[-1] = re.sub(r"\.git$", "", parts[-1])
    return "/".join(parts)


def _fork_source(key: str) -> str | None:
    """The repository a GitHub fork was made from, as a repo_key, or None
    (not GitHub, not a fork, or gh unreachable: then the name match below
    still applies)."""
    if not key.startswith("github.com/") or key.count("/") != 2:
        return None
    try:
        r = subprocess.run(["gh", "api", "repos/" + key.split("/", 1)[1],
                            "--jq", ".source.html_url // .parent.html_url // empty"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return repo_key(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def known(urls: list[str], path: Path = MANIFEST,
          forks=None) -> list[tuple[str, str]]:
    """Each candidate URL with `taken` if the training set or any holdout
    round, sealed or not, already holds its repository, else `new`.

    It matches on the repository, not the URL text: case, scheme, www,
    .git and a /tree/... path don't matter, a GitHub fork reads as the
    repository it was forked from, and a repository of the same name under
    another owner or host (a mirror, or a fork gh can't see) reads taken
    too. Erring towards taken costs a candidate; erring the other way costs
    the round its independence. It answers per URL only and never names the
    board that holds it, so a round's picker can screen candidates without
    reading earlier rounds."""
    held = set()
    try:
        rows = [b for section in ("boards", "holdout")
                for b in _raw(path, section)]
    except (SystemExit, yaml.YAMLError):
        # _raw's message, or the YAML parser's quoted line, can name the
        # board; a picker must not see it
        raise SystemExit("known: the manifest or a holdout round file is "
                         "malformed; ask its maintainer to fix it") from None
    for b in rows:
        for u in [b.get("url")] + [(b.get(r) or {}).get("url")
                                   for r in ("rev_a", "rev_b")]:
            if u:
                held.add(repo_key(u))
    names = {k.rsplit("/", 1)[-1] for k in held}
    forks = forks or _fork_source
    out = []
    for u in urls:
        k = repo_key(u)
        src = forks(k)
        hit = k in held or k.rsplit("/", 1)[-1] in names or (
            src is not None and (src in held or src.rsplit("/", 1)[-1] in names))
        out.append((u, "taken" if hit else "new"))
    return out


def load_all(path: Path = MANIFEST) -> list[dict]:
    return load(path) + load(path, "holdout")


def repo_dir(cache: Path, b: dict, rev: str | None = None) -> Path:
    """The checkout a revision's files are read from. A board whose
    revisions sit side by side is one checkout at `commit`; a revision with a
    `commit` of its own (a repo that kept its revisions only in history) gets
    its own checkout."""
    sha = (b.get(rev) or {}).get("commit") or b["commit"] if rev else b["commit"]
    return cache / "repos" / f"{b['id']}@{sha[:12]}"


def unfetched(cache: Path, boards: list[dict], sealed: int | None) -> str:
    """Why a batch that reads the boards' checkouts (abs_max_batch,
    land_batch) should not run yet: no revision of the set is fetched, so it
    would read no part and write an empty report the sweep then reads as
    "nothing to add". "" when at least one revision is there."""
    revs = [repo_dir(cache, b, r) for b in boards
            for r in ("rev_a", "rev_b") if r in b]
    if not revs or any(d.is_dir() for d in revs):
        return ""
    return (f"none of the set's {len(revs)} revisions is fetched: run "
            "errata_corpus.py fetch"
            + (f" --sealed {sealed}" if sealed is not None else "")
            + " first")


def fetch(cache: Path, b: dict) -> None:
    by_dest: dict[Path, tuple[str, set]] = {}
    for r in ("rev_a", "rev_b"):
        dest = repo_dir(cache, b, r)
        sha = b[r].get("commit") or b["commit"]
        by_dest.setdefault(dest, (sha, set()))[1].update(
            str(Path(b[r][k]).parent) for k in ("sch", "pcb", "cpl") if b[r].get(k))
    for dest, (sha, dirs) in by_dest.items():
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout",
                            b["url"], str(dest)], check=True)
        subprocess.run(["git", "-C", str(dest), "sparse-checkout", "set", *sorted(dirs)],
                       check=True)
        subprocess.run(["git", "-C", str(dest), "checkout", "-q", sha], check=True)


def matches(violation: dict, catch: dict) -> bool:
    """The finding is the defect: same kind, and the net or one of the refs."""
    if violation.get("kind") != catch["kind"]:
        return False
    if catch.get("net") and violation.get("net") != catch["net"]:
        return False
    refs = set(catch.get("refs") or ())
    return not refs or bool(refs & set(violation.get("refs") or ()))


# A sweep finding is a defect's when it names a part or net the defect's
# text names (sweep_hits). A defect whose text names no ref ("an 0402
# resistor, C844504, on an 0603 footprint") is matched by what the finding
# says of the part instead: its check one of the checks for the defect's fault class, and a
# part token of its message (a part number, a package, an LCSC number) in
# the defect's text. Only fault classes listed here get that second match.
CLASS_CHECKS = {
    "footprint": {"check_fp_package", "check_fp_geometry", "fp_verify",
                  "check_bom_sync", "check_courtyard", "check_model_fit",
                  "check_fp_attr", "check_body_clash"},
    "package": {"check_fp_package", "check_fp_geometry", "fp_verify",
                "check_bom_sync"},
}
# Pin-state fault classes (a strap read at reset, a pin's datasheet state,
# a line asserting the wrong way): their findings come from check_straps
# and two netlist_audit rules. A strap finding lists only the controller
# in its refs; the resistors that set the pin are in its pull_refs, and a
# defect text naming one of them is the finding's (how `pull`). A text that
# names no ref is matched by role (how `role`): the strap's name or a part
# token of the finding's message (the part's Value) in the text. Never by
# being any error on the board, nor by a bare kind word (strap, latch).
PIN_STATE_CLASSES = ("pin state", "strap", "polarity", "reset-state")
PIN_STATE_KINDS = {"netlist_audit": {"latch_enable_polarity",
                                     "drive_level_mismatch"}}
PIN_STATE_SCRIPTS = {"check_straps"}
_REF = re.compile(r"[A-Z]{1,3}\d{1,4}")
CASE_SIZES = {"01005", "0201", "0402", "0603", "0805", "1206", "1210", "1812",
              "2010", "2512"}


def _tokens(text: str) -> set[str]:
    """Upper-cased words of a text, a plural `s` after a digit dropped
    ("LM358s" are LM358)."""
    out = set()
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9._\-]*", text or ""):
        w = w.rstrip(".,-_")
        if re.search(r"\ds$", w):
            w = w[:-1]
        out.add(w.upper())
    return out


def _part_tokens(msg: str) -> set[str]:
    """The words of a finding's message that name a part: a passive case
    size, or four characters or more with a letter and a digit that are not
    a reference designator (a bare number is a dimension, not a part)."""
    return {w for w in _tokens(msg)
            if w in CASE_SIZES
            or (len(w) >= 4 and re.search(r"\d", w) and re.search(r"[A-Z]", w)
                and not _REF.fullmatch(w))}


def defect_text(d: dict) -> str:
    return f"{d.get('summary') or ''} {d.get('source_quote') or ''}"


def _pin_state(script: str, v: dict) -> bool:
    return script in PIN_STATE_SCRIPTS or \
        v.get("kind") in PIN_STATE_KINDS.get(script, ())


def _role_words(v: dict) -> set[str]:
    """Words naming a pin-state finding's part by role: the strap's name
    and the part tokens of its message (the part's Value). A bare kind
    word (strap, latch, enable) names no part and does not count."""
    out = set(_part_tokens(v.get("msg") or ""))
    if v.get("strap"):
        out |= {w for w in _tokens(str(v["strap"])) if len(w) >= 3}
    return out


def sweep_hits(d: dict, sweep_res: dict) -> list[tuple[str, dict, str]]:
    """The rows of a board's sweep (gone on rev B) that are this defect:
    (check, finding, how), how `ref` or `net` when the defect's text names
    the finding's part or net, `part` when the text names no ref and the
    finding's check fits the fault class and its message names a part
    token the text has. For a pin-state class: `pull` when a ref of the
    text is a resistor setting the strap, `role` when the text names no
    ref and names the finding's part by role (PIN_STATE_CLASSES)."""
    text = defect_text(d)
    words = _tokens(text)
    refs = set(re.findall(r"\b[A-Z]{1,3}\d{1,4}\b", text))
    fc = (d.get("fault_class") or "").lower()
    checks = set().union(*(v for k, v in CLASS_CHECKS.items() if k in fc))
    pin_state = any(k in fc for k in PIN_STATE_CLASSES)
    out = []
    for script, r in sweep_res.items():
        if not isinstance(r, dict):
            continue
        for v in r.get("gone_on_rev_b") or []:
            net = (v.get("net") or "").strip("/").upper()
            if refs & set(v.get("refs") or ()):
                out.append((script, v, "ref"))
            elif net and net in words:
                out.append((script, v, "net"))
            elif not refs and script in checks and \
                    _part_tokens(v.get("msg") or "") & words:
                out.append((script, v, "part"))
            elif pin_state and _pin_state(script, v) and \
                    refs & set(v.get("pull_refs") or ()):
                out.append((script, v, "pull"))
            elif pin_state and _pin_state(script, v) and \
                    not refs - _tokens(str(v.get("strap") or "")) and \
                    _role_words(v) & words:
                # a strap named like a ref (IO0) is the finding's pin, no part
                out.append((script, v, "role"))
    return out


def score(cache: Path, b: dict) -> dict:
    """Each defect of `b` against its saved sweep: {id: [(check, kind, how)]}.
    No sweep.json: {}."""
    f = cache / "runs" / b["id"] / "sweep.json"
    if not f.is_file():
        return {}
    res = json.loads(f.read_text(encoding="utf-8"))
    return {d["id"]: [(s, v.get("kind"), how) for s, v, how in sweep_hits(d, res)]
            for d in b["defects"]}


# KiCad 8's board format, the first with footprint fields as `property`
KICAD8_PCB = 20240108


def _upgraded(b: dict, rev: str, repo: Path, empty: Path) -> Path:
    """The revision's own file, or, for one older
    than KiCad 8 (a `module`-era file, which geom reads no footprints from,
    or a KiCad 6/7 one, whose references are `fp_text` that placelib and
    check_connector_fit skip every footprint over, #1123), a copy `kicad-cli pcb upgrade` brought to the current format, as intake
    does to every board it takes in. The copy sits in the run dir and is
    reused while the source is unchanged."""
    import hashlib
    import re
    src = repo / b[rev]["pcb"]
    head = src.read_text(encoding="utf-8", errors="replace")[:400]
    m = re.search(r"\(version\s+(\d+)\)", head)
    if m and int(m.group(1)) >= KICAD8_PCB:
        return src
    dest = empty.parent / f"{rev}-upgraded.kicad_pcb"
    stamp = dest.with_suffix(".src")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    if dest.is_file() and stamp.is_file() and stamp.read_text() == digest:
        return dest
    sys.path.insert(0, str(SCRIPTS / "lib"))
    import env
    cli = env.find_kicad_cli()
    if not cli:
        raise SystemExit(f"{b['id']} {rev}: a pre-KiCad-6 board needs kicad-cli "
                         "to upgrade (bin/hwde env)")
    import shutil
    shutil.copyfile(src, dest)
    r = subprocess.run([str(cli), "pcb", "upgrade", str(dest)],
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise SystemExit(f"{b['id']} {rev}: kicad-cli pcb upgrade failed: "
                         f"{(r.stderr or r.stdout).strip()[-200:]}")
    stamp.write_text(digest)
    return dest


def _netlist(b: dict, rev: str, repo: Path, empty: Path) -> Path:
    """The netlist of the revision's schematic, in the run dir: kicad-cli's
    export, or for a KiCad 4/5 schematic (which kicad-cli exports empty)
    legacy_net's. Kept while the schematic is unchanged."""
    import hashlib
    sys.path.insert(0, str(SCRIPTS / "lib"))
    import env
    import legacy_net
    sch = repo / b[rev]["sch"]
    net = empty.parent / f"{rev}.net"
    stamp = net.with_suffix(".net.src")
    digest = hashlib.sha256(str(sch).encode() + sch.read_bytes()).hexdigest()
    if net.is_file() and stamp.is_file() and stamp.read_text() == digest:
        return net
    stamp.unlink(missing_ok=True)
    if legacy_net.is_legacy(sch):
        r = legacy_net.netlist(sch, net, pcb=repo / b[rev]["pcb"])
        if r["status"] != "pass":
            raise SystemExit(f"{b['id']} {rev}: {r['error']}")
    else:
        cli = env.find_kicad_cli()
        if not cli:
            raise SystemExit(f"{b['id']} {rev}: a netlist needs kicad-cli "
                             "(bin/hwde env)")
        subprocess.run([str(cli), "sch", "export", "netlist", "-o", str(net),
                        str(sch)], capture_output=True, text=True,
                       timeout=900, check=True)
    stamp.write_text(digest)
    return net


def _pcb(b: dict, rev: str, repo: Path, empty: Path) -> Path:
    """The board a check reads: _pins_pcb's (the revision's file brought to
    KiCad 8, with its schematic's pin names), then with the part numbers the
    board's own sources name for the footprints that carry none, as
    partnum_backfill gives them: the schematic's symbol fields, the BOM files
    in the board's folder, parts.json. Every board gets the same step; it
    only adds an LCSC or MPN field where the footprint has no such field.
    The other revision's own sources come last (partnum_backfill's
    other_revision: the same ref, where its footprint and Value match), so
    a board whose BOM ships with one revision only gets its part numbers
    from the same sources on both, and a finding does not look gone or new
    only because of the BOM.
    The copy sits in the run dir (`{rev}-partnum.kicad_pcb`, with what
    partnum_backfill said in `{rev}-partnum.json`), nothing is written into
    the checkout, and it is reused while its inputs are unchanged."""
    import hashlib
    base = _pins_pcb(b, rev, repo, empty)
    dest = empty.parent / f"{rev}-partnum.kicad_pcb"
    report = empty.parent / f"{rev}-partnum.json"
    stamp = dest.with_suffix(".src")
    net = None
    sch = repo / b[rev]["sch"] if b[rev].get("sch") else None
    if sch is not None and sch.is_file():
        try:
            net = _netlist(b, rev, repo, empty)
        except (SystemExit, subprocess.SubprocessError, OSError):
            net = None
    else:
        sch = None
    other = _other_rev(b, rev, repo, empty)
    digest = hashlib.sha256(
        base.read_bytes() + b"\0" + str(repo / b[rev]["pcb"]).encode()
        + b"\0" + (net.read_bytes() if net else b"")
        + b"\0" + json.dumps(other.get("key")).encode()
        + b"\0" + (SCRIPTS / "partnum_backfill.py").read_bytes()).hexdigest()
    if stamp.is_file() and stamp.read_text().split("\n")[0] == digest:
        return dest if stamp.read_text().split("\n")[1:2] == ["written"] \
            else base
    stamp.unlink(missing_ok=True)
    dest.unlink(missing_ok=True)
    cmd = [sys.executable, str(SCRIPTS / "partnum_backfill.py"),
           "--pcb", str(base), "--src-pcb", str(repo / b[rev]["pcb"]),
           "--repo", str(repo), "--out", str(dest),
           "--out-report", str(report)]
    if net:
        cmd += ["--netlist", str(net)]
    if sch:
        cmd += ["--sch", str(sch)]
    cmd += other.get("args", [])
    subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    try:
        status = json.loads(report.read_text(encoding="utf-8"))["status"]
    except (OSError, ValueError, KeyError):
        status = "error"
    if status != "written" or not dest.is_file():
        dest.unlink(missing_ok=True)
        status = status if status != "written" else "error"
    stamp.write_text(f"{digest}\n{status}")
    return dest if status == "written" else base


def _other_rev(b: dict, rev: str, repo: Path, empty: Path) -> dict:
    """partnum_backfill's --other-* arguments for the board's other
    revision (its pin-named board, checkout, netlist and schematic), and a
    key of their contents for _pcb's reuse stamp; {} when there is none or
    it cannot be read. The other checkout is found next to this one
    (repo_dir's `<cache>/repos/`), wherever the run dir sits: abs_max_batch
    keeps its own under `abs-max/<set>/work/`."""
    import hashlib
    orev = "rev_b" if rev == "rev_a" else "rev_a"
    if not (b.get(orev) or {}).get("pcb"):
        return {}
    cache = repo.parent.parent
    orepo = repo_dir(cache, b, orev)
    if not (orepo / b[orev]["pcb"]).is_file():
        return {}
    try:
        opcb = _pins_pcb(b, orev, orepo, empty)
    except (SystemExit, subprocess.SubprocessError, OSError):
        return {}
    args = ["--other-pcb", str(opcb),
            "--other-src-pcb", str(orepo / b[orev]["pcb"]),
            "--other-repo", str(orepo)]
    key = [hashlib.sha256(opcb.read_bytes()).hexdigest(),
           str(orepo / b[orev]["pcb"])]
    osch = orepo / b[orev]["sch"] if b[orev].get("sch") else None
    if osch is not None and osch.is_file():
        try:
            onet = _netlist(b, orev, orepo, empty)
            args += ["--other-netlist", str(onet)]
            key.append(hashlib.sha256(onet.read_bytes()).hexdigest())
        except (SystemExit, subprocess.SubprocessError, OSError):
            pass
        args += ["--other-sch", str(osch)]
    return {"args": args, "key": key}


def _pins_pcb(b: dict, rev: str, repo: Path, empty: Path) -> Path:
    """The revision's file (brought to KiCad 8 by
    _upgraded where older), with the pin names its own schematic gives the
    pads that carry none, as pin_backfill gives a board board_init made
    before #1220. Every board gets the same step, from its own schematic
    only: pin_backfill names a pad only where the board's net agrees with
    the schematic's, and writes nothing when under half agree. The named
    copy sits in the run dir (`{rev}-pins.kicad_pcb`, with what pin_backfill
    said in `{rev}-pins.json`), nothing is written into the checkout, and it
    is reused while the board, the schematic and pin_backfill are unchanged.
    A revision with no schematic, or one whose netlist will not export, is
    read without the names."""
    import hashlib
    base = _upgraded(b, rev, repo, empty)
    if not b[rev].get("sch") or not (repo / b[rev]["sch"]).is_file():
        return base
    dest = empty.parent / f"{rev}-pins.kicad_pcb"
    report = empty.parent / f"{rev}-pins.json"
    stamp = dest.with_suffix(".src")
    sch = repo / b[rev]["sch"]
    digest = hashlib.sha256(
        base.read_bytes() + b"\0" + str(sch).encode() + sch.read_bytes()
        + b"\0" + (SCRIPTS / "pin_backfill.py").read_bytes()).hexdigest()
    if stamp.is_file() and stamp.read_text().split("\n")[0] == digest:
        return dest if stamp.read_text().split("\n")[1:2] == ["written"] \
            else base
    stamp.unlink(missing_ok=True)
    dest.unlink(missing_ok=True)
    try:
        net = _netlist(b, rev, repo, empty)
    except (SystemExit, subprocess.SubprocessError, OSError) as e:
        report.write_text(json.dumps({"status": "no_netlist",
                                      "error": str(e)[:300]}))
        stamp.write_text(f"{digest}\nno_netlist")
        return base
    subprocess.run([sys.executable, str(SCRIPTS / "pin_backfill.py"),
                    "--pcb", str(base), "--netlist", str(net),
                    "--out", str(dest), "--out-report", str(report)],
                   capture_output=True, text=True, timeout=900)
    try:
        status = json.loads(report.read_text(encoding="utf-8"))["status"]
    except (OSError, ValueError, KeyError):
        status = "error"
    if status != "written" or not dest.is_file():
        dest.unlink(missing_ok=True)
        status = status if status != "written" else "error"
    stamp.write_text(f"{digest}\n{status}")
    return dest if status == "written" else base


def _netlist_audit(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["netlist_audit.py", "--sch", str(repo / b[rev]["sch"]),
            "--constraints", str(empty)]


def _check_mate_pins(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["check_mate_pins.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty)]


def board_constraints(b: dict, rev: str, repo: Path) -> Path | None:
    """The revision's own constraints.json, if its project ships one: next to
    the board file, else at the checkout's root. The same lookup on every
    board, with nothing written per board; none found, none used."""
    pcb = repo / b[rev]["pcb"]
    for d in (pcb.parent, repo):
        f = d / "constraints.json"
        if f.is_file():
            return f
    return None


def _check_current(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    # a catch's own constraints (a non-empty file) win; otherwise the
    # board's shipped constraints.json, where one exists
    cons = empty
    try:
        stated = json.loads(empty.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        stated = None
    if not stated:
        cons = board_constraints(b, rev, repo) or empty
    return ["check_current.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(cons)]


def _check_pinouts(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["check_pinouts.py", "--sch", str(repo / b[rev]["sch"]),
            "--constraints", str(empty)]


def _check_connector_fit(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["check_connector_fit.py", "--pcb", str(_pcb(b, rev, repo, empty))]


def _check_silk(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["check_silk.py", "--pcb", str(_pcb(b, rev, repo, empty))]


def _check_wicking(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """Vias in or beside SMD pads, and untented vias under part bodies."""
    return ["check_wicking.py", "--pcb", str(_pcb(b, rev, repo, empty))]


def _check_mounting(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """A board big enough to need screws with no mounting hole (#1088)."""
    return ["check_mounting.py", "--pcb", str(_pcb(b, rev, repo, empty))]


# training board ids whose checks read each ref's LCSC listing (G15):
# empty unless `run --listings` set it, so the sweep and every other caller
# reads no listing
LISTINGS: set[str] = set()
_LISTED: dict[tuple, Path] = {}   # (id, rev, run dir) -> its listings folder


def _listing_parts(b: dict, rev: str, repo: Path, empty: Path) -> Path | None:
    """With --listings, on a training board: `{rev}-listings/parts.json` in
    the run dir, one row per ref of the board the checks read (_pcb's copy)
    that names an LCSC code or an MPN in its own fields (partnum_backfill's
    reading of them), then parts_enrich.py --parts on that folder, so a
    coded row gets its LCSC listing (description, category, datasheet,
    attributes) from parts_enrich's cache, fetched at its own pace where the
    cache has none. A row with an MPN and no code stays without a listing.
    Nothing is written into the board or its checkout. None when the flag
    is off or the board is not in LISTINGS."""
    if b.get("id") not in LISTINGS:
        return None
    key = (b["id"], rev, str(empty.parent))
    if key in _LISTED:   # once per board-rev, whatever checks read it
        return _LISTED[key]
    sys.path.insert(0, str(SCRIPTS))
    import partnum_backfill as pnb
    pcb = _pcb(b, rev, repo, empty)
    out = empty.parent / f"{rev}-listings"
    out.mkdir(exist_ok=True)
    groups: dict[tuple, list[str]] = {}
    for fp in pnb.footprints(pcb.read_text(encoding="utf-8", errors="replace")):
        got: dict[str, str] = {}
        for k, v in (fp.get("props") or {}).items():
            kind = pnb.kind_of(k)
            if kind in ("code", "mpn") and kind not in got:
                c = pnb.clean(kind, v[0])  # (value, start, end)
                if c:
                    got[kind] = c
        if got and fp.get("ref"):
            groups.setdefault((got.get("code"), got.get("mpn")),
                              []).append(fp["ref"])
    rows = [{"refdes": sorted(refs), **({"lcsc": c} if c else {}),
             **({"mpn": m} if m else {})}
            for (c, m), refs in sorted(groups.items(),
                                       key=lambda kv: sorted(kv[1]))]
    # written afresh each time: parts_enrich merges into it, from its cache
    (out / "parts.json").write_text(
        json.dumps({"parts": rows}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    p = subprocess.run([sys.executable, str(SCRIPTS / "parts_enrich.py"),
                        "--parts", str(out), "--out", str(out / "enrich.json")],
                       capture_output=True, text=True, timeout=3600)
    if p.returncode:
        # said, not swallowed: a failed enrich leaves bare rows, and the
        # "on" run would read as "listings changed nothing"
        tail = "\n".join(((p.stderr or "") + (p.stdout or "")).strip()
                         .splitlines()[-5:])
        print(f"listings: parts_enrich failed on {b['id']}/{rev} "
              f"(rc {p.returncode}); its checks run on bare rows\n{tail}",
              file=sys.stderr, flush=True)
    _LISTED[key] = out
    return out


def _check_esd(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """On the board alone: clamps at its external connectors. --parts names
    a folder that does not exist, so the victims' abs max is not read from
    whatever parts/ the foreign repo keeps (#1089); with --listings, the
    run dir's parts.json of LCSC listings (_listing_parts) instead."""
    parts = _listing_parts(b, rev, repo, empty) or empty.parent / "no-parts"
    return ["check_esd.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty), "--parts", str(parts)]


def _check_ratings(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """Each pin's rating against its net, rated from hwde's library
    extractions only: --parts is an empty folder in the run dir (the foreign
    repo's parts/ is not read, and check_ratings needs the folder to exist)
    and --power-tree names no file, so a rail's volts come from its net name.
    audit() runs it with HWDE_LEDGER_WRITE=0, so no ledger.json lands in the
    cached repo. It runs through errata_ratings.py, the same check with each
    rated part's source added (rated_from), for the coverage count.
    When abs_max_batch.py has read the board's set (#1339), its folder
    (abs_max_dir) is passed as --extractions: hwde's library still wins.
    With --listings, --parts is the run dir's parts.json of LCSC listings
    (_listing_parts) instead of the empty folder."""
    parts = _listing_parts(b, rev, repo, empty) \
        or empty.parent / "ratings-no-parts"
    parts.mkdir(exist_ok=True)
    ext = abs_max_dir(repo.parent.parent, b)
    return ["errata_ratings.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty), "--parts", str(parts),
            "--power-tree", str(empty.parent / "no-power-tree.md"),
            *(["--extractions", str(ext)] if ext.is_dir() else [])]


def set_label(b: dict) -> str:
    """The board's set: `training`, or `round-N` for a holdout board swept
    in round N (sealed or not)."""
    r = (b.get("swept") or {}).get("round")
    return f"round-{r}" if r else "training"


def abs_max_dir(cache: Path, b: dict) -> Path:
    """Where abs_max_batch.py writes the extractions read for the board's
    set, in the cache that holds the board's checkout."""
    return cache / "abs-max" / set_label(b) / "ext"


def land_dir(cache: Path, b: dict) -> Path:
    """Where land_batch.py writes the pad numbering read for the board's
    set (#1288), in the cache that holds the board's checkout."""
    return cache / "land" / set_label(b) / "ext"


def _check_bom_sync(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["check_bom_sync.py", "--pcb", str(_pcb(b, rev, repo, empty)), "--live"]


def _land_args(b: dict, repo: Path) -> list[str]:
    """--land: the set's land_batch.py output (report.json and ext/), so a
    part landing kept, or refused as a misfit, is judged by what landing
    read (lib/landing.py)."""
    ext = land_dir(repo.parent.parent, b)
    return ["--land", str(ext.parent)] if ext.is_dir() else []


def _check_fp_package(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["check_fp_package.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--live"] + _land_args(b, repo)


def _check_fp_geometry(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    return ["check_fp_geometry.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--live"] + _land_args(b, repo)


def _fp_verify(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """fp_verify's board mode (#1285): the pad-numbering checks on each
    footprint as placed, against the record its LCSC number or MPN finds in
    the set's land_batch.py readings (land_dir, passed as --parts; #1288),
    else hwde's extractions (no parts/ in a foreign tree)."""
    cmd = ["fp_verify.py", "--pcb", str(_pcb(b, rev, repo, empty))]
    ext = land_dir(repo.parent.parent, b)
    return cmd + (["--parts", str(ext)] if ext.is_dir() else [])


def _check_thermal(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """On the board alone: with no thermal entry it screens the power ICs
    reference/thermal_parts.yaml knows (#884)."""
    return ["check_thermal.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty)]


def _check_straps(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """On the board, with the netlist kicad-cli exports from its schematic
    (what the pipeline puts beside an hwde board)."""
    return ["check_straps.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--netlist", str(_netlist(b, rev, repo, empty))]


def _dfm(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """dfm's shipped-CPL check on the CPL this revision published (`cpl:`).
    dfm judges a foreign CPL only with its models kept beside it (else its
    verdicts would hang on whatever this machine has cached), so the CPL is
    copied into the run dir with an easyeda/ beside it that the check fills
    live and later runs reuse. Only the placement group runs: the catch is a
    CPL row, and the board's own copper rules are other checks' to judge."""
    import shutil
    src = b[rev].get("cpl")
    if not src:
        raise SystemExit(f"{b['id']} {rev}: a dfm catch needs the revision's cpl:")
    stage = empty.parent / f"{rev}-cpl"
    (stage / "easyeda").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(repo / src, stage / "CPL.csv")
    return ["dfm_check.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--cpl", str(stage / "CPL.csv"), "--no-polarity",
            "--skip", "copper,drill,silk,castellation,zone_fill,netlist"]


def _model_dirs(repo: Path) -> list[str]:
    """--model-dir for each *.3dshapes folder in the checkout, where a model
    whose path does not resolve (an absolute path from the designer's
    machine) is looked up by name."""
    return [a for d in sorted(repo.rglob("*.3dshapes"))
            if d.is_dir() and ".git" not in d.relative_to(repo).parts
            for a in ("--model-dir", str(d))]


def _check_courtyard(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """Courtyard overlaps between placed footprints (#1540)."""
    return ["check_courtyard.py", "--pcb", str(_pcb(b, rev, repo, empty))]


def _check_body_clash(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """The 3D bodies against each other, the holes and the outline (#1540).
    No --parts (no foreign parts/ is read, so no drawn overhang is excused);
    the checkout's *.3dshapes folders are --model-dir, and audit() points
    KIPRJMOD at the revision's own board folder (MODEL_CHECKS)."""
    return ["check_body_clash.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty), *_model_dirs(repo)]


def _check_model_fit(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """Each footprint's 3D model on its own pads (#1540); KIPRJMOD as for
    check_body_clash."""
    return ["check_model_fit.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty)]


def _check_antenna(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """A module's antenna keepout and edge placement (#1540)."""
    return ["check_antenna.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty)]


def _check_converter(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
    """Switchers judged from the board alone (#1540): reference/
    converter_limits.yaml and inductor_ratings.yaml, rails from net names and
    feedback dividers, no load current stated."""
    return ["check_converter.py", "--pcb", str(_pcb(b, rev, repo, empty)),
            "--constraints", str(empty),
            "--table", str(ROOT / "reference" / "converter_limits.yaml")]


def _from_registry(script: str):
    """The runner for a check that needs nothing but the board, the empty
    constraints and the exported netlist (#1723): its argv is the --pcb its
    checks.d entry takes, its required args, and its optional --constraints
    and --netlist, the netlist exported only for a check that reads one."""
    entry = yaml.safe_load((SCRIPTS / "checks.d" / f"{script}.yaml")
                           .read_text(encoding="utf-8"))

    def run(b: dict, rev: str, repo: Path, empty: Path) -> list[str]:
        args = list(entry.get("args") or [])
        opt = entry.get("optional") or {}
        for k in ("constraints", "netlist"):
            if k in opt and opt[k][0] not in args:
                args += opt[k]
        listings = _listing_parts(b, rev, repo, empty) \
            if "parts" in opt else None
        if listings and opt["parts"][0] not in args:
            args += opt["parts"]
        fill = {"{constraints}": lambda: str(empty),
                "{netlist}": lambda: str(_netlist(b, rev, repo, empty)),
                "{parts}": lambda: str(listings)}
        return [f"{script}.py", "--pcb", str(_pcb(b, rev, repo, empty)),
                *(fill[a]() if a in fill else a for a in args)]
    run.__name__ = f"_{script}"
    return run


# checks.d checks the sweep runs from their registry entry (#1723)
REGISTRY_RUNNERS = (
    "check_amp_input", "check_backfeed", "check_calcs", "check_cap_load", "check_ddr_timing",
    "check_ep_paste", "check_fp_attr", "check_fw", "check_isolation",
    "check_kelvin", "check_ldo_esr", "check_length_groups",
    "check_model_paths",
    "check_net_tie", "check_pin_caps", "check_power_path", "check_rail_budget",
    "check_reset_drive", "check_rf_match", "check_si", "check_stackup",
    "check_surge", "check_transformer", "check_usb_phy", "check_via_stubs",
    "check_vias", "mlcc_dcbias")

# checks.d checks the sweep leaves out, each with the issue that says why:
# check_testpoints reads level-shifted signals named *_3V3 as power rails,
# 34 of its 35 rev-A-only hits in the training sweep;
# check_dru_probe proves the rules in a .kicad_dru beside the board, and the
# sweep's board is a run-dir copy with none beside it, so it could only say
# nothing to judge;
# check_keepout reads the keep-outs a constraints.json declares, and the
# sweep's is empty;
# check_brief reads the workspace's requirements.md and design notes, and a
# foreign board has neither
SWEEP_LEFT_OUT = {"check_testpoints": "#1727", "check_dru_probe": "#2003",
                  "check_keepout": "#1608", "check_brief": "#1706"}


# checks that open 3D models: the board they read is a copy in the run dir,
# so audit() sets KIPRJMOD to the revision's own board folder and
# ${KIPRJMOD} model paths resolve as KiCad would resolve them there
MODEL_CHECKS = {"check_body_clash", "check_model_fit"}


# script -> its argv on one revision (empty constraints: what hwde reads
# before anyone has written one)
RUNNERS = {"netlist_audit": _netlist_audit, "check_mate_pins": _check_mate_pins,
           "check_current": _check_current, "check_straps": _check_straps,
           "check_bom_sync": _check_bom_sync,
           "check_fp_package": _check_fp_package,
           "check_fp_geometry": _check_fp_geometry,
           "check_connector_fit": _check_connector_fit,
           "check_silk": _check_silk, "check_thermal": _check_thermal,
           "check_pinouts": _check_pinouts, "check_esd": _check_esd,
           "check_ratings": _check_ratings,
           "check_wicking": _check_wicking,
           "check_mounting": _check_mounting,
           "fp_verify": _fp_verify,
           "dfm": _dfm,
           "check_courtyard": _check_courtyard,
           "check_body_clash": _check_body_clash,
           "check_model_fit": _check_model_fit,
           "check_antenna": _check_antenna,
           "check_converter": _check_converter,
           **{s: _from_registry(s) for s in REGISTRY_RUNNERS}}


class CheckCrashed(SystemExit):
    """A check that wrote no report, or a report whose status is "error": its
    return code, its error and the tail of its output ride along, so a crash
    is never read as "no finding" (#1189). A check under checklib's contract
    prints its error JSON on stdout with exit 2 and leaves stderr empty."""

    TAIL = 20

    def __init__(self, msg: str, rc: int | None, stderr: str | None,
                 stdout: str | None = None):
        self.rc = rc
        self.check_error = None
        for ln in reversed((stdout or "").splitlines()):
            try:
                self.check_error = json.loads(ln).get("error")
                break
            except (ValueError, AttributeError):
                continue
        self.tail = (stderr or "").rstrip("\n").splitlines()[-self.TAIL:]
        super().__init__(f"{msg} (rc {rc})" + (
            f": {self.check_error}" if self.check_error else "") + "".join(
            f"\n  {ln}" for ln in self.tail))


IMPORTED_SYMBOL = re.compile(r'\(symbol\s+"[^":]*-[a-z0-9_]+-import:', re.IGNORECASE)


def typed_repo(cache: Path, b: dict, rev: str) -> Path:
    """The revision's checkout as the checks read it: when a schematic in it
    holds imported symbols, a copy in the run dir with lib_pin_types applied
    to each such sheet (#1494); otherwise the checkout itself. The copy is
    remade while the sheets or lib_pin_types change."""
    import hashlib
    import shutil
    repo = repo_dir(cache, b, rev)
    sheets = [f for f in sorted(repo.rglob("*.kicad_sch"))
              if ".git" not in f.relative_to(repo).parts and f.is_file()]
    hit = [f for f in sheets
           if IMPORTED_SYMBOL.search(f.read_text(encoding="utf-8", errors="replace"))]
    if not hit:
        return repo
    h = hashlib.sha256((SCRIPTS / "lib_pin_types.py").read_bytes())
    for f in hit:
        h.update(str(f.relative_to(repo)).encode() + b"\0" + f.read_bytes())
    dest = cache / "runs" / b["id"] / f"{rev}-typed"
    stamp = dest.parent / f"{rev}-typed.src"
    if dest.is_dir() and stamp.is_file() and stamp.read_text() == h.hexdigest():
        return dest
    stamp.unlink(missing_ok=True)
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(repo, dest, symlinks=True,
                    ignore=shutil.ignore_patterns(".git"))
    sys.path.insert(0, str(SCRIPTS))
    import lib_pin_types as lpt
    for f in hit:
        t = dest / f.relative_to(repo)
        index, span = lpt.symbol_index(t)
        text, _ = lpt.retype(t.read_text(encoding="utf-8"),
                             lpt.build_rules(index, {})[0], None, span)
        t.write_text(text, encoding="utf-8")
    stamp.write_text(h.hexdigest())
    return dest


def audit(cache: Path, b: dict, rev: str, script: str,
          constraints: dict | None = None) -> list[dict]:
    """`script` on one revision, with `constraints` as its constraints.json
    (none: an empty one)."""
    tag = ""
    if constraints:
        import hashlib
        tag = "-c" + hashlib.sha1(json.dumps(constraints, sort_keys=True)
                                  .encode()).hexdigest()[:8]
    out = cache / "runs" / b["id"] / f"{rev}-{script}{tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # a report left by an earlier run must not stand in for this one
    out.unlink(missing_ok=True)
    empty = out.parent / f"constraints{tag}.json"
    empty.write_text(json.dumps(constraints or {}), encoding="utf-8")
    repo = typed_repo(cache, b, rev)
    cmd, *args = RUNNERS[script](b, rev, repo, empty)
    env = {**os.environ, "HWDE_LEDGER_WRITE": "0"}
    if script in MODEL_CHECKS:
        env["KIPRJMOD"] = str((repo / b[rev]["pcb"]).parent.resolve())
    try:
        # nothing is written into the foreign tree (check_ratings' ledger)
        p = subprocess.run([sys.executable, str(SCRIPTS / cmd), *args,
                            "--out", str(out)],
                           capture_output=True, text=True, timeout=900,
                           env=env)
    except subprocess.TimeoutExpired as e:
        err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) \
            else e.stderr
        raise CheckCrashed(f"{b['id']} {rev}: {script} timed out after 900 s",
                           None, err)
    if not out.is_file():
        raise CheckCrashed(f"{b['id']} {rev}: {script} wrote no report",
                           p.returncode, p.stderr, p.stdout)
    rep = json.loads(out.read_text(encoding="utf-8"))
    if rep.get("status") == "error":
        raise CheckCrashed(f"{b['id']} {rev}: {script} reported an error",
                           p.returncode, p.stderr,
                           json.dumps({"error": rep.get("error")}))
    return rep.get("violations", [])


def _key(v: dict) -> tuple:
    return (v.get("kind"), v.get("net"), tuple(sorted(v.get("refs") or ())))


# Findings that say what a check could not judge, not that something is wrong.
# The sweep lists them under `coverage_gone_on_rev_b`, apart from the triage
# rows in `gone_on_rev_b`; a part list that changed between revisions is
# enough to make one disappear on rev B.
# Kinds that only say what a check couldn't judge, never that the board is
# wrong: rating_no_attributes is an error because it blocks verify until the
# parts row is filled, but it judges nothing about the part. body_unjudged
# names the connectors with no readable 3D model; its ref list changes with
# the model files, so it reads as gone on most boards (#1540).
# usb_phy_unknown names a USB part the check has no record for, and
# length_group_undeclared a bus with no length group in the constraints,
# which the sweep always passes empty (#1723).
COVERAGE_KINDS = {"check_ratings": {
    "rating_unrated", "rating_no_datasheet_read", "rating_datasheet_unassessed",
    "rating_regulator_output_unjudged", "rating_no_attributes"},
    "check_body_clash": {"body_unjudged"},
    "check_usb_phy": {"usb_phy_unknown"},
    "check_length_groups": {"length_group_undeclared"}}


def _n(v) -> int:
    """A report field as a count: a list or dict by its length, a number as is."""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, (list, tuple, dict)):
        return len(v)
    return 0


def _rows(rep: dict) -> list[dict]:
    return [c for c in rep.get("checked") or () if isinstance(c, dict)]


def _sum(rep: dict, *keys: str) -> int:
    return sum(_n(c.get(k)) for c in _rows(rep) for k in keys)


# What each check's report shows it actually judged on a board (items it
# checked, parts it compared): a check that says nothing_to_judge only when it
# finds no part of its kind otherwise counts as judging a board it looked at
# and judged nothing on. Read only from the report; the checks are untouched.
EVIDENCE = {
    "check_current": lambda r: _n(r.get("checked")),
    "check_thermal": lambda r: _n(r.get("checked")),
    "check_esd": lambda r: _sum(r, "connectors"),
    "check_silk": lambda r: _sum(r, "silk_items", "refdes_checked"),
    "check_mounting": lambda r: _n(r.get("checked")),
    "check_wicking": lambda r: _sum(r, "vias", "smd_pads"),
    "check_straps": lambda r: _sum(r, "mcus"),
    "check_fp_geometry": lambda r: sum(_n(v) for v in (r.get("judged") or {}).values())
    if isinstance(r.get("judged"), dict) else _n(r.get("judged")),
    "check_fp_package": lambda r: _n(r.get("judged")),
    "fp_verify": lambda r: sum(_n(v) for v in (r.get("judged") or {}).values()),
    "check_ratings": lambda r: _n(r.get("pins_checked")) + _n(
        (r.get("operating_range") or {}).get("parts_checked"))
    + _n(r.get("listing_comparison")) + _n(r.get("parts_rated_unextracted")),
    "check_pinouts": lambda r: _n(r.get("connectors")),
    "check_mate_pins": lambda r: sum(_n(r.get(k)) for k in
                                     ("pairs", "stated_mates", "standard_headers",
                                      "unkeyed_groups")),
    "check_connector_fit": lambda r: _n(r.get("edges")) + sum(
        1 for p in r.get("parts") or () if isinstance(p, dict) and p.get("pins")),
    "check_bom_sync": lambda r: sum(1 for v in (r.get("legs") or {}).values() if v),
    "netlist_audit": lambda r: _n(r.get("pins_connected")) + sum(
        _n(v) for k, v in r.items()
        if k.endswith(("_checked", "_judged")) and isinstance(v, int)),
    "dfm": lambda r: _n((r.get("coverage") or {}).get("ran")),
}

# Findings that say a check couldn't judge something, for the coverage count
# only (the triage rows keep them): they don't show the check judged a board.
NOT_A_JUDGEMENT = {**COVERAGE_KINDS, "check_straps": {"mcu_unknown"}}


def _not_judged_count(nj) -> int:
    if isinstance(nj, dict):
        return sum(len(v) if isinstance(v, (list, tuple)) else
                   int(v) if isinstance(v, int) else 1 for v in nj.values())
    if isinstance(nj, (list, tuple)):
        return len(nj)
    return 1 if nj else 0


def coverage(rep: dict, script: str | None = None) -> dict:
    """What a check's report says it could judge on a board. `judged` only when
    it made at least one finding (not a can't-judge note) or its report shows
    something it judged (EVIDENCE); `nothing_to_judge` (its reason) when it
    says so; `judged_nothing` when it judged nothing and didn't say why.
    `not_judged` counts the items it named but couldn't judge (a list, or a
    dict of reason -> items or a count). For the footprint checks,
    `parts_judged` / `parts_not_judged` count parts; for check_ratings,
    `parts_judged` and `parts_by_source` count the parts it rated."""
    n = _not_judged_count(rep.get("not_judged"))
    out: dict = {"not_judged": n}
    if script in ("check_fp_geometry", "check_fp_package", "fp_verify"):
        out["parts_judged"] = EVIDENCE[script](rep)
        out["parts_not_judged"] = n
    if script == "check_ratings" and isinstance(rep.get("rated_from"), dict):
        # every part it compared with a known voltage, by source
        # (errata_ratings.py): pins_checked counts datasheet pins only
        out["parts_judged"] = len(rep["rated_from"])
        out["parts_by_source"] = dict(sorted(Counter(
            rep["rated_from"].values()).items()))
    if rep.get("nothing_to_judge"):
        return {"status": "nothing_to_judge",
                "reason": str(rep["nothing_to_judge"])[:200], **out}
    if script is None or script not in EVIDENCE:
        return {"status": "judged", **out}
    skip = NOT_A_JUDGEMENT.get(script, set())
    found = any(v.get("kind") not in skip for v in rep.get("violations") or ()
                if isinstance(v, dict))
    judged = found or EVIDENCE[script](rep) > 0
    return {"status": "judged" if judged else "judged_nothing", **out}


def coverage_line(rows: list[tuple[str, str, dict]]) -> list[str]:
    """Per check, over the swept boards (rev A): how many it judged, how many
    gave it nothing to judge, how many had items it couldn't judge, and how
    many it crashed on. Shows where a score can't move: a check that judges
    nothing on a set can't catch anything on it."""
    per: dict[str, dict[str, int]] = {}
    for _bid, script, r in rows:
        c = per.setdefault(script, {"judged": 0, "nothing_to_judge": 0,
                                    "judged_nothing": 0, "with_not_judged": 0,
                                    "crashed": 0})
        if "error" in r:
            c["crashed"] += 1
            continue
        cov = r.get("coverage")
        if not cov:
            continue
        c[cov["status"]] += 1
        c["with_not_judged"] += bool(cov.get("not_judged"))
        if "parts_judged" in cov:
            c["parts_judged"] = c.get("parts_judged", 0) + cov["parts_judged"]
        if "parts_not_judged" in cov:
            c["parts_not_judged"] = (c.get("parts_not_judged", 0)
                                     + cov["parts_not_judged"])
        for src, n in (cov.get("parts_by_source") or {}).items():
            by = c.setdefault("by_source", {})
            by[src] = by.get(src, 0) + n

    def parts(c: dict) -> str:
        if "parts_judged" not in c:
            return ""
        out = f"; parts judged {c['parts_judged']}"
        if "by_source" in c:
            out += " (" + ", ".join(f"{k} {n}" for k, n in sorted(
                c["by_source"].items(), key=lambda kv: (-kv[1], kv[0]))) + ")"
        if "parts_not_judged" in c:
            out += f", parts not_judged {c['parts_not_judged']}"
        return out
    return [f"coverage {s}: judged {c['judged']}, nothing_to_judge "
            f"{c['nothing_to_judge']}, judged nothing (unsaid) "
            f"{c['judged_nothing']}, with not_judged items "
            f"{c['with_not_judged']}, crashed {c['crashed']}" + parts(c)
            for s, c in sorted(per.items())]


# A word kept in a blocker label: a lowercase word, a lowercase kind
# (snake_case), a lowercase path to a reference table, or a short all-caps
# word with no digit (MCU, JLC). Part numbers, refs, nets, footprint names,
# quoted and parenthesised text are dropped, so a label carries no board's
# names and can go to builders as a count.
_WORD = re.compile(r"^(?:[a-z][a-z'-]*[a-z]|[a-z]|[a-z]+(?:_[a-z]+)+"
                   r"|[a-z_/]+\.(?:yaml|json|csv|md)|[A-Z]{2,5}(?:s|'s)?|[A-Z][a-z'-]+)"
                   r"[,.;:]?$")


def blocker_label(text) -> str:
    """A reason a check gave, as a label that names nothing on the board."""
    t = str(text or "")
    t = re.sub(r"\([^()]*\)|\[[^\[\]]*\]|(?<![A-Za-z])'[^']*'(?![A-Za-z])"
               r"|\"[^\"]*\"", " ", t)
    words = [w for w in t.split() if _WORD.match(w)]
    out = " ".join(words).strip(" ,.;:")
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    out = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", out)
    # a name scrubbed off the end leaves its preposition dangling
    out = re.sub(r"(?:\s+(?:on|for|in|of|with|to|at|by|from|a|an|the|and|or))+$",
                 "", out).strip(" ,.;:")
    return out[:120].rsplit(" ", 1)[0] if len(out) > 120 else (out or "unlabelled")


def _item_label(item) -> str:
    """One not_judged item's reason: a dict's reason/why/kind; a string
    `kind: ...` by its kind, `REFS (part): why` by its why."""
    if isinstance(item, dict):
        return blocker_label(item.get("reason") or item.get("why")
                             or item.get("kind") or "")
    head, sep, tail = str(item).partition(": ")
    kind = head.split(" ", 1)[0]
    if sep and re.match(r"^[a-z]+(?:_[a-z]+)+$", kind):
        return kind
    if sep and re.match(r"^[a-z][a-z_ ]*$", head):
        return blocker_label(head)
    return blocker_label(tail if sep else head)


def blockers(rep: dict | None, cov: dict | None, crash: dict | None = None,
             pins: str | None = None) -> dict:
    """Why a check judged less than all of one board (rev A), from its own
    report: `board` is why it judged nothing there (its nothing_to_judge
    reason, "no reason given" when it gave none, "timeout" or "crashed");
    `items` counts the items it named but couldn't judge, by reason;
    `inputs` notes what the harness couldn't give it (pin names the
    schematic couldn't supply), on a board it didn't judge."""
    out: dict = {"board": None, "items": {}}
    if crash is not None:
        out["board"] = "timeout" if "timed out" in str(crash.get("error")) \
            else "crashed"
    elif cov and cov.get("status") == "nothing_to_judge":
        out["board"] = blocker_label((rep or {}).get("nothing_to_judge")
                                     or cov.get("reason"))
    elif cov and cov.get("status") == "judged_nothing":
        out["board"] = "no reason given"
    nj = (rep or {}).get("not_judged")
    items: dict[str, int] = {}
    if isinstance(nj, dict):
        for k, v in nj.items():
            n = len(v) if isinstance(v, (list, tuple, dict)) else \
                int(v) if isinstance(v, int) and not isinstance(v, bool) else 1
            items[blocker_label(k)] = items.get(blocker_label(k), 0) + n
    elif isinstance(nj, (list, tuple)):
        for it in nj:
            k = _item_label(it)
            items[k] = items.get(k, 0) + 1
    elif nj:
        items["unlabelled"] = 1
    out["items"] = items
    if out["board"] and pins in ("no_netlist", "error", "mismatch", "no_source"):
        out["inputs"] = [f"pin names: {pins}"]
    return out


def _pin_status(cache: Path, b: dict, rev: str = "rev_a") -> str | None:
    """What the pin-name step said for a revision (its stamp's second line)."""
    stamp = cache / "runs" / b["id"] / f"{rev}-pins.src"
    try:
        lines = stamp.read_text(encoding="utf-8").split("\n")
    except OSError:
        return None
    return lines[1] if len(lines) > 1 else None


def blocker_lines(rows: list[tuple[str, str, dict]]) -> list[str]:
    """Per check, over the swept boards: how many boards each reason kept
    it from judging (a check that gave none counts under "no reason given"),
    and how many items it named but couldn't judge, by reason. Counts and
    labels only, no board names: this reaches builders' logs."""
    per: dict[str, tuple[dict, dict, dict, dict]] = {}
    for _bid, script, r in rows:
        bl = r.get("blockers")
        if not bl:
            continue
        brd, its, on, inp = per.setdefault(script, ({}, {}, {}, {}))
        if bl.get("board"):
            brd[bl["board"]] = brd.get(bl["board"], 0) + 1
        for k, n in (bl.get("items") or {}).items():
            its[k] = its.get(k, 0) + n
            on[k] = on.get(k, 0) + 1
        for k in bl.get("inputs") or ():
            inp[k] = inp.get(k, 0) + 1

    def order(d: dict) -> list:
        return sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))
    out = []
    for s, (brd, its, on, inp) in sorted(per.items()):
        out.append(f"blockers {s}: boards not judged: "
                   + ("; ".join(f"{k} {n}" for k, n in order(brd)) or "none")
                   + (" | inputs missing: " + "; ".join(
                       f"{k} {n}" for k, n in order(inp)) if inp else "")
                   + " | items not judged: "
                   + ("; ".join(f"{k} {n} on {on[k]} board(s)"
                                for k, n in order(its)) or "none"))
    return out


def sweep(cache: Path, b: dict) -> dict:
    """Every check the corpus runs, on both revisions, with nothing said about
    the defects: the blind run a holdout board gets before its errata are read
    against the findings. dfm runs only where the revision published a CPL.
    What comes back per check: the rev A findings with no twin on rev B (same
    kind, net and refs), the ones the fix could have removed, and the counts.
    A check's coverage notes (COVERAGE_KINDS) go under coverage_gone_on_rev_b,
    not among those rows."""
    res: dict = {}
    for script in RUNNERS:
        if script == "dfm" and not (b["rev_a"].get("cpl") and b["rev_b"].get("cpl")):
            continue
        try:
            a, z = (audit(cache, b, rev, script) for rev in ("rev_a", "rev_b"))
        except CheckCrashed as e:
            res[script] = {"error": str(e).splitlines()[0][:300], "rc": e.rc,
                           "check_error": e.check_error,
                           "stderr_tail": e.tail}
            res[script]["blockers"] = blockers(None, None, res[script],
                                               _pin_status(cache, b))
            continue
        except (SystemExit, subprocess.SubprocessError, OSError) as e:
            res[script] = {"error": str(e)[:300]}
            res[script]["blockers"] = blockers(None, None, res[script],
                                               _pin_status(cache, b))
            continue
        zk = {_key(v) for v in z}
        gone = [v for v in a if _key(v) not in zk]
        cov = COVERAGE_KINDS.get(script, set())
        res[script] = {"rev_a": len(a), "rev_b": len(z),
                       "gone_on_rev_b": [v for v in gone if v.get("kind") not in cov]}
        if cov:
            res[script]["coverage_gone_on_rev_b"] = [
                v for v in gone if v.get("kind") in cov]
        rep = cache / "runs" / b["id"] / f"rev_a-{script}.json"
        try:
            report = json.loads(rep.read_text(encoding="utf-8"))
            res[script]["coverage"] = coverage(report, script)
            res[script]["blockers"] = blockers(
                report, res[script]["coverage"], pins=_pin_status(cache, b))
        except (OSError, ValueError):
            pass
    out = cache / "runs" / b["id"] / "sweep.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    return res


def run(cache: Path, b: dict) -> dict:
    found: dict[tuple[str, str, str], list[dict]] = {}
    res = {}
    for d in b["defects"]:
        c = d.get("catch")
        if not c:
            continue
        if c["script"] not in RUNNERS:
            res[d["id"]] = {"ran": False}
            continue
        hit = {}
        for rev in ("rev_a", "rev_b"):
            cons = (c.get("constraints") or {}).get(rev) or {}
            key = (rev, c["script"], json.dumps(cons, sort_keys=True))
            if key not in found:
                try:
                    found[key] = audit(cache, b, rev, c["script"], cons)
                except CheckCrashed as e:
                    found[key] = e
            if isinstance(found[key], CheckCrashed):
                e = found[key]
                hit = {"crashed": c["script"], "error": str(e).splitlines()[0][:300],
                       "rc": e.rc, "check_error": e.check_error}
                break
            hit[rev] = any(matches(v, c) for v in found[key])
        res[d["id"]] = {"ran": True, **hit}
    (cache / "runs" / b["id"]).mkdir(parents=True, exist_ok=True)
    (cache / "runs" / b["id"] / "result.json").write_text(json.dumps(res, indent=1))
    return res


def outcome(d: dict, r: dict | None) -> str:
    if not d.get("catch"):
        return d["verdict"]
    if d.get("caught_by"):
        how = outcome({k: v for k, v in d.items() if k != "caught_by"}, r)
        return f"{how}, since {d['caught_by']}"
    if not r or not r.get("ran"):
        return f"{d['verdict']} (not run here)"
    if r.get("crashed"):
        return f"crashed: {r['crashed']}"
    if r["rev_a"] and not r["rev_b"]:
        return "caught on rev A, gone on rev B"
    if r["rev_a"]:
        return "REGRESSED: fires on rev B too"
    return "REGRESSED: not found on rev A"


def _board_rows(cache: Path, b: dict, blind: bool) -> list[str]:
    rf = cache / "runs" / b["id"] / "result.json"
    res = json.loads(rf.read_text()) if rf.exists() else {}
    head = "| defect | class | " + ("blind sweep | " if blind else "") + \
        "pcb-flow on rev A | follow-up |"
    # one checkout at `commit`, or a commit per revision (_checkout)
    at = f"`{b['commit'][:12]}`" if b.get("commit") else \
        f"`{b['rev_a']['commit'][:12]}` (rev A), `{b['rev_b']['commit'][:12]}` (rev B)"
    lines = [f"### {b['id']}: {b['rev_a']['name']} -> {b['rev_b']['name']}", "",
             f"[{b['url']}]({b['url']}) at {at}, {b['licence']}; "
             f"errata `{b['source']}`." + (
                 f" Holdout round {b['swept']['round']}, swept blind with "
                 f"pcb-flow `{b['swept']['flow'][:12]}` on "
                 f"{b['swept']['date']}." if blind else ""), "",
             head, "|---|---|" + ("---|" if blind else "") + "---|---|"]
    for d in b["defects"]:
        catch = d.get("catch")
        how = outcome(d, res.get(d["id"]))
        if catch:
            how += f" (`{catch['script']}` {catch['kind']}" + (
                ", with constraints" if catch.get("constraints") else "") + ")"
        lines.append((f"| {d['id']}: {d['summary']} | {d['fault_class']} | "
                      + (f"{d['blind']} | " if blind else "")
                      + f"{how} | {d.get('follow_up') or d.get('note') or ''} |"
                      ).replace("\n", " "))
    return lines + [""]


def _counts(boards: list[dict], field: str) -> tuple[str, int, int]:
    """(summary, caught, denominator). A not_pinnable defect is left out of
    the denominator and named after the summary's semicolon."""
    count: dict[str, int] = {}
    left = 0
    for b in boards:
        for d in b["defects"]:
            v = d[field].replace("caught_with_constraints", "caught")
            if v == LEFT_OUT:
                left += 1
                continue
            count[v] = count.get(v, 0) + 1
    total = sum(count.values())
    summary = ", ".join(f"{v} {k}" for k, v in sorted(count.items()))
    if left:
        summary += f"; {left} {LEFT_OUT} left out"
    return summary, count.get("caught", 0), total


ROUNDS = """\
## A new holdout round

A holdout board stays blind only until its findings are read against its
errata; after that its defects are known, and a rule written later is no
longer tested by it. So each round of rules is scored on a fresh holdout
round, pinned and swept before those rules are:

1. Before the round's rules are scored, an agent who has not read the
   boards picks about 20 errata from boards nobody here has read, chosen as
   the earlier rounds were: a public KiCad repository with a licence
   (`fetch` upgrades a pre-KiCad-6 board with kicad-cli), where a later
   revision fixes a defect the designer's own errata quote, both revisions
   pinned to a commit, and no repository an earlier round or the training
   set holds. `errata_corpus.py known URL...` screens candidates without
   reading those rounds: it prints `new` or `taken` per URL, matching the
   repository (a fork or a same-named mirror reads taken), and names no board.
2. Each goes in the round's own sealed file, `holdout/round-N.yaml`
   (a `holdout:` list), with `swept: {flow: SHA, date, round: N}`, SHA
   being main as it stands, and its defects with the designer's quote,
   before anyone reads the findings. `errata_corpus.py sweep --sealed N
   ID...` runs every check on both revisions; `load` merges the sealed
   files, so `run` and `table` see them too. A sealed round's boards are
   left out of `fetch`, `run` and `sweep` unless `--sealed N` asks for them.
   Every holdout round's boards, sealed or not, live in the holdout cache
   (`--sealed-cache`, default ~/.cache/hwde-holdout), apart from the
   training cache, which holds training boards only. To have
   check_ratings read the round's ICs' absolute-maximum ratings, run
   `abs_max_batch.py --round N` (`--sealed N` for a sealed round) before
   the sweep: it prints counts only, and the sweep reads its folder.
   `land_batch.py --round N` (`--sealed N`) does the same for fp_verify's
   pad numbering, read from the datasheets' pin drawings (#1288).
3. Each defect's `blind` is then judged from that sweep alone and never
   changes. Rules written after it may still catch it (`verdict`, with the
   rule in `caught_by`); a rule seeded from a holdout defect moves its board
   to `boards:`.
4. Report three numbers: training, the earlier rounds with the rules
   written since (known boards, not an independent test), and round N
   blind. Round N is known once read: the next round of rules gets round
   N+1.
5. Add the round's misses to `docs/miss-taxonomy.md`, one class per check,
   and re-rank it: the next rules go to the top classes. While the round is
   sealed, its member lines go in `holdout/round-N-members.md`, and the
   taxonomy says only how many members each class has from it.

**Keeping a sealed round blind.** Until a round is unsealed, its defects
live only in the repo's top `holdout/` folder: `holdout/round-N.yaml`,
`holdout/round-N-members.md` and `holdout/round-N-errata.md` (written by
`table`). It is outside `reference/` and `docs/`, so a grep there for a part
or a check doesn't reach them. Rule builders open none of these, nor the round's
boards or errata upstream, and their briefs quote only the taxonomy's
Ranked table. Only the round's scorers read them. A builder's own corpus
sweep globs the training cache's `repos/` or `runs/`, which hold training
boards only, and never passes `--sealed` or opens the holdout cache.
`tests/test_holdout_sealed.py` fails if a sealed defect id appears in any
other tracked file, if a sealed board is reachable from the default sweep,
or if any holdout board sits in the training cache. Every command also
stops, with a count and no ids, when its training cache (`--cache`,
HWDE_ERRATA_CACHE or the default) holds any holdout board's checkout or
report, or a holdout round's part set (`abs-max/round-N`, `land/round-N`):
a copy of the cache taken before the holdout had its own cache still
carries those boards, and a glob over it can seed a rule from their hits.
Unsealing a
round (when a newer round replaces it as the blind test) moves its boards
into `reference/errata_corpus.yaml` (their files stay in the holdout
cache) and its members into the taxonomy.
"""


SEALED_NOTE = (
    "Sealed: its boards and defects are in `holdout/round-{r}-errata.md`,"
    " for the round's scorers only. Rule builders don't open it, or the"
    " round's boards and errata; see \"A new holdout round\".")


def sealed_table(cache: Path, holdout: list[dict], r: int) -> str:
    """The per-board section of a sealed round, kept out of the main doc."""
    lines = [f"# Holdout round {r} (sealed, scorers only)", "",
             "Rule builders: stop here. This file names the round's defects, and",
             "a rule written after reading it is no longer tested by the round.",
             "Written by `bin/pcb-flow errata_corpus table` from",
             f"`holdout/round-{r}.yaml`.", ""]
    for b in holdout:
        if b["swept"]["round"] == r:
            lines += _board_rows(cache, b, True)
    return "\n".join(lines)


def table(cache: Path, boards: list[dict], holdout: list[dict] | None = None,
          sealed: set[int] | frozenset[int] = frozenset(),
          hcache: Path | None = None) -> str:
    """The corpus doc: training rows from `cache`, holdout rows from the
    holdout cache `hcache` (`cache` when none is given)."""
    holdout = holdout or []
    hcache = hcache or cache
    lines = ["# The real-errata corpus", "",
             "Public boards whose next revision fixed a defect the first one shipped with,",
             "quoted from the designer's own errata (`reference/errata_corpus.yaml`), and",
             "what pcb-flow's checks do with the first revision. Written by",
             "`bin/pcb-flow errata_corpus table` after `fetch`, `run` and `sweep`.", "",
             "Two sets. **Training**: most of its catches were written from the defect",
             "they catch, so its count says how well the checks fit what they were built",
             "from, not how they do on a new board. **Holdout**: boards no rule was written",
             "from, swept with every check before their findings were read against the",
             "errata; the *blind* column is that first judgement and never changes. It is",
             "the number that says how the flow does on a board it has never seen, and",
             "only for the round's first reading: each round is swept once.", ""]
    tr, tc, tn = _counts(boards, "verdict")
    left = sum(d["verdict"] == LEFT_OUT for b in boards for d in b["defects"])
    lines += ["## Count", "", f"- Training: {tc} of {tn} caught ({tr})."
              + (f" With the {LEFT_OUT} defect{'s' if left > 1 else ''} counted, "
                 f"as before #1498: {tc} of {tn + left}." if left else "")]
    rounds = sorted({b["swept"]["round"] for b in holdout})
    for r in rounds:
        hr = [b for b in holdout if b["swept"]["round"] == r]
        hb, bc, bn = _counts(hr, "blind")
        hv, vc, _ = _counts(hr, "verdict")
        lines += [f"- Holdout round {r}, blind: {bc} of {bn} caught ({hb}).",
                  f"- Holdout round {r}, with the rules written since: "
                  f"{vc} of {bn} caught ({hv})."]
    lines += ["", ROUNDS, "## Training set", ""]
    for b in boards:
        lines += _board_rows(cache, b, False)
    for r in rounds:
        lines += [f"## Holdout round {r}", ""]
        if r in sealed:
            lines += [SEALED_NOTE.format(r=r), ""]
            continue
        for b in holdout:
            if b["swept"]["round"] == r:
                lines += _board_rows(hcache, b, True)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["fetch", "run", "sweep", "table", "score",
                                        "known"],
                    help="known URL...: new or taken for each candidate "
                         "repository, naming no board (a round's picker)")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--cache")
    ap.add_argument("--sealed", type=int, action="append", default=[], metavar="N",
                    help="also take sealed round N's boards (scorers only), "
                         "from the sealed cache")
    ap.add_argument("--sealed-cache", help="the holdout cache: every holdout "
                    "round's boards, sealed or not")
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--out", default=str(DOC))
    ap.add_argument("--listings", action="store_true",
                    help="run only: check_esd, check_ratings and the checks.d "
                         "checks that take --parts read a parts.json of each "
                         "ref's LCSC listing (parts_enrich), training boards "
                         "only (G15; off until its before/after is posted)")
    a = ap.parse_args(argv)
    if a.cmd == "known":
        if not a.ids:
            ap.error("known takes one or more repository URLs")
        for u, v in known(a.ids, Path(a.manifest)):
            print(v, u)
        return 0
    if a.listings and a.cmd != "run":
        ap.error("--listings is for `run` on training boards only")
    cache = cache_root(a.cache)
    scache = sealed_cache_root(a.sealed_cache, cache)
    man = Path(a.manifest)
    rounds = sealed_rounds(man)
    held = holdout_rounds(man)
    guard_training_cache(cache, held)

    def where(b: dict) -> Path:
        # every holdout board, sealed or not, lives in the holdout cache
        return scache if b["id"] in held else cache

    left_out = []

    def wanted(b: dict) -> bool:
        if a.ids and b["id"] not in a.ids:
            return False
        if b["id"] in rounds and rounds[b["id"]] not in a.sealed:
            left_out.append(b["id"])
            return False
        return True

    def note_left_out() -> None:
        # a count, never the ids: this line reaches builders' logs
        if left_out:
            print(f"left out {len(left_out)} sealed-round board(s); "
                  "scorers add --sealed N", file=sys.stderr)
    if a.cmd == "table":
        holdout = load(man, "holdout")
        sealed = set(sealed_files(man))
        out = Path(a.out)
        out.write_text(table(cache, load(man), holdout, sealed, scache),
                       encoding="utf-8")
        for r in sorted(sealed):
            f = out.parent.parent / "holdout" / f"round-{r}-errata.md"
            f.parent.mkdir(exist_ok=True)
            f.write_text(sealed_table(scache, holdout, r), encoding="utf-8")
        return 0
    if a.cmd == "score":
        # round -> [defects, matched, boards with a saved sweep]
        per: dict[int, list[int]] = {}
        for b in load(man, "holdout"):
            if not wanted(b):
                continue
            hits = score(where(b), b)
            c = per.setdefault(held[b["id"]], [0, 0, 0])
            c[2] += bool(hits)
            for d in b["defects"]:
                h = hits.get(d["id"]) or []
                c[0] += 1
                c[1] += bool(h)
                print(d["id"], d["verdict"], json.dumps(h))
        for r, (n, m, sw) in sorted(per.items()):
            print(f"score: round {r}: {m} of {n} defects matched a finding "
                  f"gone on rev B ({sw} boards with a saved sweep)")
        note_left_out()
        return 0
    if a.cmd == "sweep":
        # unvalidated: a holdout board is fetched and swept before its
        # defects are judged, so before it has its blind verdicts
        raw = _raw(man, "holdout")
        pairs, errored, rows = 0, [], []
        for b in raw:
            if not wanted(b):
                continue
            fetch(where(b), b)
            for script, r in sweep(where(b), b).items():
                rows.append((b["id"], script, r))
                print(b["id"], script, *([f"crashed: {script}"] if "error" in r
                                         else []), json.dumps(r))
                pairs += 1
                if "error" in r:
                    errored.append(f"{b['id']} {script}")
        # a crashed check is a hole in the sweep, not a clean pass (#1189)
        print(f"sweep: {pairs} (board, check) pairs, {len(errored)} errored"
              + (": " + ", ".join(errored) if errored else ""))
        # counts per check, no board names: this reaches builders' logs too
        for line in coverage_line(rows):
            print(line)
        for line in blocker_lines(rows):
            print(line)
        note_left_out()
        return 0
    boards = [b for b in load_all(man) if wanted(b)]
    note_left_out()
    if a.listings:
        LISTINGS.update(b["id"] for b in load(man) if b["id"] not in rounds)
    bad = 0
    for b in boards:
        if a.cmd == "fetch":
            fetch(where(b), b)
        else:
            for did, r in run(where(b), b).items():
                print(did, (f"crashed: {r['crashed']} " if r.get("crashed")
                            else "") + json.dumps(r))
                bad += r.get("ran", False) and (
                    bool(r.get("crashed")) or not (r["rev_a"] and not r["rev_b"]))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
