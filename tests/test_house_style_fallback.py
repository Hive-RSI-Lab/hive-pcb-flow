"""bin/house-style-fallback/housestyle.sty builds an owner's guide (#2278).

- a guide preamble and every public house-style command build with it
                                     -> test_guide_builds_with_the_fallback
- it defines every command, environment, colour and TikZ style of the real
  house style (where that is installed)
                                     -> test_fallback_covers_the_real_style
- the skill's own short template builds with it
                                     -> test_short_template_builds
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FALLBACK = ROOT / "bin" / "house-style-fallback"
SKILLS = [os.environ.get("HWDE_PDF_MATERIAL_BUILDER"),
          Path.home() / ".claude" / "skills" / "pdf-material-builder",
          "/opt/pdf-material-builder"]
SKILL = next((Path(s) for s in SKILLS if s and (
    Path(s) / "references" / "house-style" / "housestyle.sty").is_file()), None)

needs_lualatex = pytest.mark.skipif(shutil.which("lualatex") is None,
                                    reason="lualatex not installed")
needs_skill = pytest.mark.skipif(SKILL is None,
                                 reason="pdf-material-builder not installed")

# The heading set-up is what a guide's preamble-template.tex does; the body
# uses each block once.
GUIDE = r"""
\documentclass[11pt]{article}
\usepackage{housestyle}
\usepackage{tabularx}
\hsslug{BOARD}
\hscopyrightyear{2026}\hscopyrightholder{A Maker}
\renewcommand{\sectionmark}[1]{\markboth{#1}{}}
\hssection{\leftmark}
\makeatletter
\renewcommand{\thepart}{\arabic{part}}
\newcommand{\hs@parteyebrow}{}
\titleclass{\part}{top}
\assignpagestyle{\part}{fancy}
\titleformat{\part}[display]{\hssubheadfont\color{ink}}%
  {\hsaccentlabel{Part \thepart\hs@parteyebrow}}{10pt}{}
\titlespacing*{\part}{0pt}{0pt}{24pt}
\titleformat{\subsection}{\hssubheadfont\color{ink}}{}{0pt}{}
\makeatother
\newcolumntype{Y}{>{\raggedright\arraybackslash}X}
\hsnumbersections
\begin{document}
\hsjustified
\hstitleblock{Board guide}{BOARD}{What it does.}
\part{One}
\section{Schematic}
\hslead{The lead line.}
\hsdiagram{pic.pdf}
\hsplate{pic.pdf}{Top view}{25 x 21 mm}{render}{A caption.}
\begin{hsfigure}{Figure 1 / wiring}{The legend.}
\begin{tikzpicture}[node distance=14pt]
  \node[hsnode] (a) {\hsnodetext{Supply}{24 V}{6 A}};
  \node[hsgate,right=of a] (b) {\hsnodetext{Input}{J1}{fused}};
  \node[hsrole,hsslate,right=of b] (c) {\hsrolename{Load}{LED strip}};
  \draw[hsarrow] (a) -- (b); \draw[hsfail] (b) -- (c);
\end{tikzpicture}
\hsfailnote{Reversed leads blow F1.}
\end{hsfigure}
\subsection{Parts}
\begin{hsblock}
\begin{tabularx}{\linewidth}{L{2cm}Y R{1cm}}
\hstoprule
\hshead{Ref} & \hshead{Part} & \hsaccenthead{Qty} \\
\hstoprule
U1 & a chip & 1 \\
\hstoprule
\end{tabularx}
\end{hsblock}
\begin{hsstatrow}[2]\hsstat{27.42}{USD}\hsstat{5.44}{USD}\end{hsstatrow}
\begin{hscallout}{First}Read this.\end{hscallout}
\hsclaim{A claim.}{Someone}
\hslisting{Listing 1 / build}
\begin{Verbatim}[bgcolor=codefill]
make --all
\end{Verbatim}
\hsprovenance{From tool --flag, \hsurl{https://example.com/a}.}
\hssourcespage
\begin{hssources}\item A source.\end{hssources}
\end{document}
"""

PIC = r"""\documentclass{article}\pagestyle{empty}
\begin{document}\rule{3cm}{2cm}\end{document}"""


def build(tex: Path) -> str:
    env = dict(os.environ, TEXINPUTS=f"{FALLBACK}{os.pathsep}")
    cp = subprocess.run(
        ["lualatex", "-interaction=nonstopmode", "-halt-on-error", tex.name],
        cwd=tex.parent, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=240)
    assert cp.returncode == 0, cp.stdout[-2500:]
    assert tex.with_suffix(".pdf").stat().st_size > 0
    return cp.stdout


@needs_lualatex
def test_guide_builds_with_the_fallback(tmp_path):
    (tmp_path / "pic.tex").write_text(PIC, encoding="utf-8")
    build(tmp_path / "pic.tex")
    guide = tmp_path / "guide.tex"
    guide.write_text(GUIDE, encoding="utf-8")
    log = build(guide)
    assert str(FALLBACK / "housestyle.sty") in log.replace("\n", "")


def names(text: str) -> set[str]:
    """What a document can use from a style: public hs* commands and
    environments, colours, and TikZ styles."""
    text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
    cmds = re.findall(
        r"\\(?:new|provide)command\*?\s*\{?\\(hs[a-zA-Z]+)(?![a-zA-Z@])", text)
    cmds += re.findall(r"\\NewDocumentCommand\s*\{?\s*\\(hs[a-zA-Z]+)", text)
    envs = re.findall(r"\\(?:newenvironment|newlist)\{(hs[a-z]+)\}", text)
    colours = re.findall(r"\\(?:definecolor|colorlet)\{([a-z]+)\}", text)
    styles = re.findall(r"(hs[a-z]+)/\.style", text)
    pages = re.findall(r"\\fancypagestyle\{(hs[a-z]+)\}", text)
    return ({"\\" + c for c in cmds} | {"env " + e for e in envs}
            | {"colour " + c for c in colours} | {"tikz " + t for t in styles}
            | {"page " + p for p in pages})


@needs_skill
def test_fallback_covers_the_real_style():
    real = SKILL / "references" / "house-style"
    want = names((real / "housestyle.sty").read_text(encoding="utf-8")
                 + (real / "hsdiagrams.sty").read_text(encoding="utf-8"))
    assert {"\\hsplate", "\\hslabel", "env hscallout", "env hssources",
            "colour codefill", "tikz hsnode"} <= want
    have = names((FALLBACK / "housestyle.sty").read_text(encoding="utf-8"))
    assert not want - have, "add plain versions of these to the fallback"


@needs_lualatex
@needs_skill
def test_short_template_builds(tmp_path):
    for n in ("short-template.tex", "preamble-template.tex"):
        shutil.copy(SKILL / "assets" / n, tmp_path / n)
    build(tmp_path / "short-template.tex")
