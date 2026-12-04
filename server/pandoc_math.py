"""Formula conversion from the stored LaTeX through Pandoc (texmath), batched once per export.

The stored LaTeX is the exact written form shown on screen, so it converts more faithfully than the parsed tree
(which loses explicit multiplication dots and fraction grouping). Pandoc runs as a separate program (GPL-2.0+,
not linked or distributed). Without Pandoc, exporters fall back to the tree-based converters.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import zipfile

SEPARATOR = "FTSEPARATOR"
UNCONVERTED = "FTUNCONVERTED"
TIMEOUT = 30

# Each formula travels to Pandoc inside a Markdown math span. Pandoc's Markdown reader also accepts raw Typst and
# OOXML spans and raw HTML; a teacher's formula must never be able to close its span and smuggle one in, since the
# PDF is compiled by Typst (#read would print any file under the compile root). Raw passthrough is off, and a
# formula that could end the span (an unescaped $) or open code (a backtick) is not converted at all.
READER = "markdown+tex_math_dollars-raw_attribute-raw_tex-raw_html"
_UNESCAPED_DOLLAR = re.compile(r"(?<!\\)(?:\\\\)*\$")
# Pandoc's Typst math itself uses # only for spacing (\; becomes #h(0em)) and for a framed formula (\boxed{x}, the
# blank of a recognised problem, becomes #box(stroke: black, inset: 3pt, [$ x $])); anything else is not math it wrote.
_TYPST_CODE = re.compile(r"(?<!\\)#(?!h\(|box\(stroke: black, inset: 3pt, \[\$ )|`")


def pandoc() -> str | None:
    return shutil.which(os.environ.get("FORTEACHERS_PANDOC", "pandoc"))


def convertible(formula: str) -> bool:
    """Whether a formula stays one math span in Markdown: no unescaped $ and no backtick."""
    return not _UNESCAPED_DOLLAR.search(formula) and "`" not in formula


def _markdown(latex: list[str]) -> str:
    # One formula per paragraph with a plain-word separator between them, so outputs map back by position. A
    # formula that is not convertible becomes a plain-word paragraph, so positions still line up and it maps to
    # None (no math came back for it).
    return f"\n\n{SEPARATOR}\n\n".join(f"${formula.strip()}$" if convertible(formula) else UNCONVERTED
                                        for formula in latex)


def _run(args: list[str], source: str) -> bytes | None:
    binary = pandoc()
    if binary is None or not source:
        return None
    try:
        done = subprocess.run([binary, "-f", READER, *args], input=source.encode(),
                              capture_output=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


# Pandoc 3.9 glues a script on a delimited base to the next symbol: (-1)^n\times -> \(- 1\)^ntimes, an unknown
# Typst variable that failed the whole PDF (2026-10-24). An empty group after the script restores the space.
_DELIMITED_SCRIPT = re.compile(r"([)\]|])((?:\s*[\^_]\s*(?:\{[^{}]*\}|\\[A-Za-z]+|[A-Za-z0-9])){1,2})(?!\s*[\^_])")


# Pandoc writes a cases block whose rows hold no & as a bare "{" and a "\" line break (a QA sheet's system of equations,
# 11/24 QA): inside the display() wrapper an inline fraction gets, that unmatched brace failed the whole PDF. A
# single-column system (cases, or \left\{ around an array or matrix) is given an empty second column, which is the
# form Pandoc writes as cases(delim: "{", ...).
_BRACED_SYSTEM = re.compile(r"\\left\\\{\s*\\begin\{(array|matrix)\}(?:\{[^{}]*\})?(.*?)\\end\{\1\}\s*\\right\.", re.DOTALL)
_CASES = re.compile(r"\\begin\{cases\}(.*?)\\end\{cases\}", re.DOTALL)


def _cases_with_columns(match: re.Match) -> str:
    body = match.group(1)
    if "&" in body:
        return match.group(0)
    rows = [row.strip() for row in body.split("\\\\") if row.strip()]
    return "\\begin{cases}" + "\\\\".join(f"{row} &" for row in rows) + "\\end{cases}"


def _typst_ready(formula: str) -> str:
    formula = _DELIMITED_SCRIPT.sub(r"\1\2{}", formula)
    formula = _BRACED_SYSTEM.sub(lambda m: "\\begin{cases}" + m.group(2) + "\\end{cases}", formula)
    return _CASES.sub(_cases_with_columns, formula)


def batch_typst(latex: list[str]) -> list[str | None]:
    """Typst math bodies (without $), None where Pandoc left the formula unconverted."""
    output = _run(["-t", "typst"], _markdown([_typst_ready(formula) for formula in latex]))
    if output is None:
        return [None] * len(latex)
    parts = [part.strip() for part in output.decode().split(SEPARATOR)]
    if len(parts) != len(latex):
        return [None] * len(latex)
    # Pandoc still writes the intersection as "sect", a name the bundled Typst no longer knows; it is "inter" now.
    bodies = [re.sub(r"\bsect\b", "inter", part[1:-1].strip())
              if part.startswith("$") and part.endswith("$") and len(part) > 1 else None
              for part in parts]
    # A body with Typst code in it (anything but the spacing call) did not come from the math converter.
    return [None if body is None or _TYPST_CODE.search(body) else body for body in bodies]


def batch_omml(latex: list[str]) -> list[str | None]:
    """`<m:oMath>` elements in the m: namespace, None where Pandoc produced no equation."""
    output = _run(["-t", "docx", "-o", "-"], _markdown(latex))
    if output is None:
        return [None] * len(latex)
    document = zipfile.ZipFile(io.BytesIO(output)).read("word/document.xml").decode()
    paragraphs = [p for p in re.findall(r"<w:p[ >].*?</w:p>", document, flags=re.DOTALL) if SEPARATOR not in p]
    if len(paragraphs) != len(latex):
        return [None] * len(latex)
    found = [re.search(r"<m:oMath>.*</m:oMath>", p, flags=re.DOTALL) for p in paragraphs]
    # One equation per formula: a paragraph holding anything besides its oMath element is not a converted formula.
    return [match.group(0) if match and match.group(0).count("<m:oMath>") == 1 and "<w:r>" not in match.group(0)
            else None for match in found]
