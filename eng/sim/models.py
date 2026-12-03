"""Vendor simulation models: an index, a fetch, a cache, a safety check.

Parent: resolving a named artefact via a pinned index to a verified copy
Domains: analog, power, safety

In full: resolving a named external artefact through a pinned index
to a verified local copy (a package lock: name -> url + hash -> cache). Here
the name is a part number and the artefact a SPICE model file; the same
shape serves IBIS files, thermal models or footprints.

    store = ModelStore(index, cache_dir=None, fetch=True, timeout=20)
    r = store.resolve("OPA333")
    r["status"]  "cached" | "fetched" | "local" | "missing"
    r["lib"]     absolute path to a checked file (not on "missing")
    r["subckt"], r["pins"] (the subckt's own pin names, in order),
    r["roles"]   the index's names for those pins, in the same order (what
                 the caller's bench connects: inp/inn/out/vcc/vee for an
                 op-amp)
    r["dialect"] "spice" | "pspice" (the deck must run in ngspice's PSpice
                 compatibility mode: eng.sim.ngspice honours a first line
                 "*ngbehavior psa")
    r["reason"]  why it is missing, in words a reviewer can act on
    r["sha256"], r["pinned"] (the index gave a hash and it matched)

Index (a dict, usually loaded by the caller from its own data file):
    {"<MPN>": {"url" | "path", "subckt"*, "roles", "member" (a file in a zip),
               "sha256" (of the model file itself, after unzip; required
               with a url), "dialect",
               "aliases": [other MPNs], "note"}}
Lookup is case-insensitive and also tries the MPN without its package and
reel suffixes (OPA333AIDBVR -> OPA333AIDBV -> ... -> OPA333).

Why the safety check: ngspice executes a deck's .control block, and its
`shell` command runs anything. A downloaded model is untrusted text, so a
file is used only when it holds .subckt/.model/.param/.func/.ends cards,
element lines and comments; any control block, dot command that runs,
writes or includes another file is refused, as are .options and .temp (they
would override the deck's corner), a "*#" comment (ngspice runs it as a
command) and a file over MAX_BYTES. A downloaded file must match the
index's sha256; a cached copy whose url or hash no longer matches the index
is fetched again. Nothing here is cached unless it passed.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import urllib.request
import zipfile
from pathlib import Path

ENV_CACHE = "ENG_MODEL_CACHE"
MAX_BYTES = 4_000_000
USER_AGENT = "eng-sim-models/1"

# cards a model file may hold; every other dot card is refused. Not
# .options or .temp: a model included after the deck's own would override
# its temperature and tolerances
_ALLOWED_DOT = {".subckt", ".ends", ".model", ".param", ".func", ".end",
                ".eom", ".endl"}
_BAD_WORDS = re.compile(r"(?im)^\s*\.(control|endc|exec|include|inc|lib|"
                        r"shell|system|write|save|print|plot|meas|"
                        r"measure|tran|ac|dc|op|noise)\b")
_SUBCKT = re.compile(r"(?im)^\s*\.subckt\s+(\S+)((?:[ \t]+[^\s=]+(?=\s|$))*)"
                     r"(?:[ \t]+[^\n]*)?$")
_PSPICE_HINTS = re.compile(r"(?i)(\bVALUE\s*=\s*\{|\bTABLE\s*\{|\bLIMIT\s*\(|"
                           r"\bIF\s*\(|\bE\w*\s+\S+\s+\S+\s+(LAPLACE|FREQ)\b)")


def cache_dir(explicit: str | os.PathLike | None = None) -> Path:
    if explicit:
        return Path(explicit)
    if os.environ.get(ENV_CACHE):
        return Path(os.environ[ENV_CACHE])
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "eng" / "models"


def _join_continuations(text: str) -> str:
    return re.sub(r"\n[ \t]*\+", " ", text.replace("\r\n", "\n"))


def check_text(text: str, subckt: str | None = None) -> dict:
    """Is this text a model file that is safe to .include? -> {"ok",
    "reason", "subckts": {name: [pins]}, "models": [names], "dialect"}.
    `subckt` must be one of the file's subcircuits when given."""
    out = {"ok": False, "reason": "", "subckts": {}, "models": [],
           "dialect": "spice"}
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        out["reason"] = f"over {MAX_BYTES} bytes"
        return out
    flat = _join_continuations(text)
    bad = _BAD_WORDS.search(flat)
    if bad:
        out["reason"] = (f"refused: the file holds a '{bad.group(0).strip()}'"
                         " card (models are included unseen, so only model "
                         "cards may run)")
        return out
    for ln in flat.splitlines():
        s = ln.strip()
        if s.startswith("*#"):
            # ngspice runs a "*#" comment as a control command (shell too)
            out["reason"] = (f"refused: a '*#' line ({s[:40]!r}), which "
                             "ngspice runs as a command")
            return out
        if s.startswith(".") and s.split()[0].lower() not in _ALLOWED_DOT:
            out["reason"] = f"refused: unknown dot card {s.split()[0]!r}"
            return out
    for m in _SUBCKT.finditer(flat):
        pins = [p for p in m.group(2).split()
                if p.lower() not in ("params:", "optional:")]
        out["subckts"][m.group(1).upper()] = pins
    out["models"] = [m.group(1).upper() for m in
                     re.finditer(r"(?im)^\s*\.model\s+(\S+)", flat)]
    if not out["subckts"] and not out["models"]:
        out["reason"] = "no .subckt or .model card (not a SPICE model file)"
        return out
    if subckt and subckt.upper() not in out["subckts"]:
        out["reason"] = (f"no subckt {subckt!r} in the file (it has "
                         f"{', '.join(sorted(out['subckts'])) or 'none'})")
        return out
    if _PSPICE_HINTS.search(flat):
        out["dialect"] = "pspice"
    out["ok"] = True
    return out


def _variants(mpn: str) -> list[str]:
    """OPA333AIDBVR -> [OPA333AIDBVR, OPA333AIDBV, ..., OPA333]: every
    prefix down to the part's core (its letters and first digit run)."""
    s = re.sub(r"[\s/,].*$", "", (mpn or "").strip().upper())
    s = re.sub(r"[-#](TR|T|PBF|ND|CT)$", "", s)
    m = re.match(r"[A-Z]*\d+", s)
    stop = len(m.group(0)) if m else len(s)
    return [s[:n] for n in range(len(s), stop - 1, -1)] or [s]


class ModelStore:
    def __init__(self, index: dict | None = None, *, cache=None,
                 fetch: bool = True, timeout: float = 20.0, opener=None):
        self.index: dict[str, dict] = {}
        for k, v in (index or {}).items():
            e = dict(v)
            e.setdefault("key", k)
            self.index[k.upper()] = e
            for a in e.get("aliases") or []:
                self.index.setdefault(a.upper(), e)
        self.cache = cache_dir(cache)
        self.fetch = fetch
        self.timeout = timeout
        self._open = opener or self._urlopen

    def lookup(self, mpn: str) -> dict | None:
        """The entry for an MPN, by its longest listed prefix. An entry's
        `except` prefixes are parts that share its name but not its die
        (TL072H is a newer die than the 1989 TL072 model): none of them gets
        the entry, even through a shorter prefix."""
        vs = _variants(mpn or "")
        for v in vs:
            if v in self.index:
                e = self.index[v]
                if any(vs[0].startswith(str(x).upper())
                       for x in e.get("except") or []):
                    return None
                return e
        return None

    def _urlopen(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = r.read(MAX_BYTES * 8 + 1)
        if len(data) > MAX_BYTES * 8:
            raise ValueError("download over the size limit")
        return data

    def _paths(self, e: dict) -> tuple[Path, Path]:
        key = re.sub(r"[^A-Za-z0-9_.-]", "_", e["key"])
        return self.cache / f"{key}.lib", self.cache / f"{key}.json"

    def _extract(self, data: bytes, e: dict) -> bytes:
        if not data[:2] == b"PK":
            return data
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            want = e.get("member")
            if want:
                hit = [n for n in names if n == want or
                       n.lower().endswith("/" + want.lower()) or
                       n.lower() == want.lower()]
            else:
                hit = [n for n in names if re.search(
                    r"(?i)\.(lib|cir|mod|sub|ckt|sp|txt)$", n)]
            if len(hit) != 1:
                raise ValueError(f"zip has {len(hit)} candidate model files "
                                 f"({', '.join(hit[:5]) or 'none'}); the "
                                 "index needs a 'member'")
            info = z.getinfo(hit[0])
            if info.file_size > MAX_BYTES:
                raise ValueError(f"{hit[0]} is over {MAX_BYTES} bytes")
            return z.read(hit[0])

    @staticmethod
    def _cache_current(lib: Path, meta: Path, e: dict) -> bool:
        """Does the cached copy belong to this index entry? A changed url or
        sha256 in the index means fetch again, not a stale mismatch."""
        try:
            m = json.loads(meta.read_text())
        except (OSError, ValueError):
            return False
        sha = hashlib.sha256(lib.read_bytes()).hexdigest()
        return (m.get("url") == e.get("url")
                and sha == (e.get("sha256") or "").lower())

    def resolve(self, mpn: str) -> dict:
        e = self.lookup(mpn)
        base = {"mpn": mpn, "status": "missing", "lib": None, "subckt": None,
                "pins": [], "dialect": "spice", "sha256": None,
                "pinned": False, "reason": ""}
        if e is None:
            base["reason"] = ("no vendor model in the index for this part "
                              "(add one, or the bench uses its generic "
                              "model)")
            return base
        base.update(subckt=e.get("subckt"), source=e.get("url") or
                    e.get("path"))
        lib, meta = self._paths(e)
        status = None
        data = None
        if e.get("url") and not e.get("path") and not e.get("sha256"):
            base["reason"] = ("index entry has a url but no sha256: a "
                              "downloaded model must be pinned (its text "
                              "runs inside the solver)")
            return base
        if e.get("path"):
            p = Path(e["path"])
            if not p.is_file():
                base["reason"] = f"indexed file {p} is not there"
                return base
            data, status = p.read_bytes(), "local"
        elif lib.is_file() and meta.is_file() and \
                self._cache_current(lib, meta, e):
            data, status = lib.read_bytes(), "cached"
        elif not e.get("url"):
            base["reason"] = "index entry has neither url nor path"
            return base
        elif not self.fetch:
            base["reason"] = "not cached and fetching is off"
            return base
        else:
            try:
                data = self._extract(self._open(e["url"]), e)
            except Exception as exc:  # noqa: BLE001 - any failure is "missing"
                base["reason"] = (f"fetch failed: {type(exc).__name__}: "
                                  f"{str(exc)[:200]}")
                return base
            status = "fetched"
        sha = hashlib.sha256(data).hexdigest()
        base["sha256"] = sha
        if e.get("sha256"):
            if sha != e["sha256"].lower():
                base["reason"] = (f"sha256 {sha[:12]} does not match the "
                                  f"index's {e['sha256'][:12]} (the vendor "
                                  "changed the file, or it is not theirs)")
                return base
            base["pinned"] = True
        chk = check_text(data.decode("latin-1"), e.get("subckt"))
        if not chk["ok"]:
            base["reason"] = chk["reason"]
            return base
        sub = (e.get("subckt") or next(iter(chk["subckts"]), "")).upper()
        base.update(subckt=sub, pins=chk["subckts"].get(sub, []),
                    dialect=e.get("dialect") or chk["dialect"])
        roles = e.get("roles")
        if roles and len(roles) != len(base["pins"]):
            base["reason"] = (f"index roles {roles} do not match the "
                              f"subckt's {len(base['pins'])} pins "
                              f"{base['pins']}")
            return base
        base.update(roles=list(roles or []), status=status)
        if status == "local":
            base["lib"] = str(Path(e["path"]).resolve())
        else:
            if status == "fetched":
                self.cache.mkdir(parents=True, exist_ok=True)
                lib.write_bytes(data)
                meta.write_text(json.dumps({"url": e["url"], "sha256": sha,
                                            "subckt": sub}))
            base["lib"] = str(lib.resolve())
        if not base["pinned"]:
            base["note"] = "no sha256 in the index: the file is unpinned"
        return base

    def resolve_many(self, mpns) -> dict[str, dict]:
        return {m: self.resolve(m) for m in dict.fromkeys(mpns) if m}
