"""raytrace.py - a board drawn like a photo: what `render.py --ray` adds.

KiCad's own picture is the one to check a board against. This draws the same
board from the same side with KRB-Renderer, a path tracer for KiCad boards
(krb_renderer_0_2_3/ says which build, what is changed in it and how to make
it): lamps, shadows, metal and solder mask as a camera would see them. It
needs a graphics card with Vulkan ray tracing; env.find_krbr() finds it.

One `krbr serve` holds the board on the card and draws the views one after
the other, 1 to 2 s each at 1600 x 900 once the board is loaded.

It reads a copy of the board in a temp folder beside the pictures, the one
folder its sandbox lets it write. The copy names every part model by its full
path, found the way render_png finds it. A .wrl gets a folder of its own:
KRB-Renderer opens a STEP that lies beside the .wrl a footprint names, KiCad
opens the .wrl, and LCSC's two files can sit up to 35 mm apart (metal cages
came out hanging under the board).

Like KiCad's picture it leaves out parts marked "do not populate". A part
whose model is missing is a glass box here and bare pads there; render.py's
models_missing names it for both. Pads take the finish the board file names
(solder, tin and silver are grey, OSP is copper, anything else is gold), where
KiCad draws gold on a board finished in solder.
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import env

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # scripts/, for kc

# render.py's view -> degrees above the board, degrees round from its front
# edge: the side of the board kc.render_png shows under that name
ANGLES = {
    "top": (90, 0), "bottom": (-90, 180),
    "front": (0, 0), "back": (0, 180), "left": (0, -90), "right": (0, 90),
    "iso": (45, -45), "iso_ne": (45, 45), "iso_sw": (45, -135),
    "iso_nw": (45, 135),
}
FOV = 25                    # degrees: a long lens, close to KiCad's flat view
SAMPLES = {"basic": 32}     # rays per pixel by --quality; the rest get FINE
FINE = 128
PAPER = (10, 11, 13)        # what the board lies on
LOAD_S = 180                # a board's models, read for the first time
DRAW_S = 180                # one picture, on a card others use too

MISSING = ("no ray tracer: build one with "
           "scripts/lib/krb_renderer_0_2_3/build.sh or point HWDE_KRBR at a "
           "krbr (render.py without --ray needs none)")


class RayError(RuntimeError):
    """The ray tracer could not be started, or stopped answering."""


def stage(pcb: Path, folder: Path, renv: dict | None) -> Path:
    """The copy of `pcb` in `folder` the ray tracer reads (see above)."""
    import kc
    text, found = kc.model_relink(pcb, renv)
    if text is None:
        text = pcb.read_text(encoding="utf-8", errors="replace")
    resolve = kc._model_resolver(pcb, renv)
    alone: dict[str, str] = {}
    for p in dict.fromkeys(m.group(1) for m in kc._MODEL_RE.finditer(text)):
        f = resolve(p)
        if f.suffix.lower() in (".wrl", ".wrz") and f.is_file():
            own = folder / "models" / str(len(alone))
            own.mkdir(parents=True)
            alone[p] = str(shutil.copy(f, own / f.name))
    src = folder / pcb.name
    src.write_text(kc._absolute_models(text, resolve, alone), encoding="utf-8")
    pro = pcb.with_suffix(".kicad_pro")
    if pro.is_file():                     # the silkscreen's ${VARS} live there
        shutil.copy(pro, src.with_suffix(".kicad_pro"))
    return src


class Serve:
    """One `krbr serve`: a board on the card, a line in and a line out per
    picture. A second request would cancel the first, so draw() waits."""

    def __init__(self, exe: Path, board: Path, renv: dict | None, cli: Path):
        e = dict(os.environ if renv is None else renv)
        # it asks kicad-cli for the lettering, and only looks on PATH
        e["PATH"] = os.pathsep.join([str(Path(cli).parent), e.get("PATH", "")])
        self.log = board.parent / "krbr.log"
        with open(self.log, "wb") as log:
            self.proc = subprocess.Popen(
                [str(exe), "serve", str(board), "--spectral", "--fresh",
                 "--transparent", "--idle", "60"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                cwd=board.parent, env=e, text=True, encoding="utf-8",
                errors="replace")
        self.lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self._answer("ready", LOAD_S)

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.lines.put(line.rstrip("\n"))
        self.lines.put("")                # it has ended

    def _answer(self, want: str, timeout: float) -> None:
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            raise RayError(f"no answer in {timeout:g} s: {self.tail()}") from None
        if line.split(" ")[0] != want:
            raise RayError(line or f"it stopped: {self.tail()}")

    def tail(self) -> str:
        text = self.log.read_text(encoding="utf-8", errors="replace")
        return " | ".join(text.strip().splitlines()[-4:])[-600:]

    def grain(self) -> str:
        """Why its pictures are grainy, in krbr's words; "" when they aren't.
        It draws on without the denoiser and only its log says so."""
        text = self.log.read_text(encoding="utf-8", errors="replace")
        found = re.search(r"no noise removal[^\n]*", text)
        return found[0] if found else ""

    def draw(self, view: str, out: Path, width: int, height: int,
             samples: int) -> None:
        up, turn = ANGLES[view]
        try:
            self.proc.stdin.write(f"{view} {width} {height} {samples} fit "
                                  f"{up} {turn} {FOV} {out}\n")
            self.proc.stdin.flush()
        except OSError:
            raise RayError(f"it stopped: {self.tail()}") from None
        self._answer("done", DRAW_S)

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
            self.proc.wait()


def on_paper(png: Path, out: Path) -> None:
    """The picture on PAPER, with no transparency: a board cut out against
    white loses its glass and its shadows."""
    from PIL import Image
    im = Image.open(png).convert("RGBA")
    flat = Image.new("RGBA", im.size, (*PAPER, 255))
    flat.alpha_composite(im)
    flat.convert("RGB").save(out)


def render(pcb: Path, views: list[str], out_dir: Path, *, cli: Path,
           width: int, height: int, quality: str) -> list[dict]:
    """<out_dir>/<stem>_<view>_ray.png for each view, as render.py outputs."""
    import kc
    exe = env.find_krbr()
    if exe is None:
        raise env.EnvError(MISSING)
    renv, err = kc.render_env(cli)
    if err:
        raise env.EnvError(err)
    results, serve, why = [], None, ""
    with tempfile.TemporaryDirectory(dir=out_dir, prefix="_tmp_ray_") as td:
        folder = Path(td).resolve()
        try:
            for view in views:
                out = out_dir / f"{pcb.stem}_{view}_ray.png"
                if not why:
                    raw = folder / f"{view}.png"
                    try:
                        serve = serve or Serve(exe, stage(pcb, folder, renv),
                                               renv, cli)
                        serve.draw(view, raw, width, height,
                                   SAMPLES.get(quality, FINE))
                        on_paper(raw, out)
                    except (RayError, OSError) as e:
                        why = f"{type(e).__name__}: {e}"
                results.append({"view": f"{view}_ray", "path": str(out),
                                "status": "error" if why else "pass",
                                "stderr_tail": why or serve.grain()})
        finally:
            if serve:
                serve.close()
    return results
