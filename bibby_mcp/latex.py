"""Deterministic LaTeX work: compile a document, lint it, measure it.

This is the part a language model cannot do by reasoning. It runs TeX and reads
the real log, so the answer is the compiler's, not a guess.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile

from .core import ToolError

ENGINES = ("pdflatex", "lualatex", "xelatex")
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+\.(tex|bib|sty|cls|bbl|txt|md|csv|tikz)$")
MAX_LOG = 12000


def engine_available(engine: str) -> bool:
    return shutil.which(engine) is not None


def _safe_files(files) -> dict[str, str]:
    out: dict[str, str] = {}
    if not files:
        return out
    if not isinstance(files, dict):
        raise ToolError("files must be an object of filename to text content.")
    for name, content in files.items():
        if not SAFE_NAME.match(str(name)):
            raise ToolError(
                f"'{name}' is not an allowed filename. Use letters, digits, dot, dash or underscore, "
                "with .tex, .bib, .sty, .cls, .bbl, .txt, .md, .csv or .tikz."
            )
        if len(str(content)) > 400_000:
            raise ToolError(f"'{name}' is larger than 400 KB; this tool is for source, not assets.")
        out[str(name)] = str(content)
    return out


def compile_tex(source: str, files=None, engine: str = "pdflatex", timeout: int = 45) -> dict:
    if not source.strip():
        raise ToolError("Give the LaTeX source to compile.")
    engine = engine if engine in ENGINES else "pdflatex"
    if not engine_available(engine):
        raise ToolError(
            f"{engine} is not installed on this machine. Install TeX Live (or use the hosted server) "
            "to compile; lint_latex and document_stats work without TeX."
        )
    extra = _safe_files(files)
    workdir = tempfile.mkdtemp(prefix="bibby-tex-")
    try:
        main = "main.tex"
        with open(os.path.join(workdir, main), "w", encoding="utf-8") as fh:
            fh.write(source)
        for name, content in extra.items():
            with open(os.path.join(workdir, name), "w", encoding="utf-8") as fh:
                fh.write(content)

        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": workdir,
            "TEXMFVAR": workdir,
            "TEXMFCACHE": workdir,
            "openout_any": "p",
            "openin_any": "p",
            "SOURCE_DATE_EPOCH": "0",
        }
        cmd = [engine, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", main]
        passes = []
        timed_out = False
        for _ in range(3):
            try:
                proc = subprocess.run(
                    cmd, cwd=workdir, env=env, capture_output=True, text=True, timeout=timeout, check=False
                )
                passes.append(proc)
            except subprocess.TimeoutExpired:
                timed_out = True
                break
            log_path = os.path.join(workdir, "main.log")
            log = open(log_path, encoding="utf-8", errors="replace").read() if os.path.exists(log_path) else ""
            has_bib = any(n.endswith(".bib") for n in extra) or "\\bibliography{" in source
            if proc.returncode != 0 or not has_bib:
                break
            if shutil.which("bibtex") and os.path.exists(os.path.join(workdir, "main.aux")):
                subprocess.run(["bibtex", "main"], cwd=workdir, env=env, capture_output=True, text=True, timeout=timeout, check=False)

        log_path = os.path.join(workdir, "main.log")
        log = open(log_path, encoding="utf-8", errors="replace").read() if os.path.exists(log_path) else ""
        pdf_path = os.path.join(workdir, "main.pdf")
        pages = None
        if os.path.exists(pdf_path) and shutil.which("pdfinfo"):
            try:
                info = subprocess.run(["pdfinfo", "main.pdf"], cwd=workdir, capture_output=True, text=True, timeout=15, check=False)
                match = re.search(r"Pages:\s+(\d+)", info.stdout)
                pages = int(match.group(1)) if match else None
            except Exception:  # noqa: BLE001
                pages = None
        if pages is None and os.path.exists(pdf_path):
            with open(pdf_path, "rb") as fh:
                pages = max(1, fh.read().count(b"/Type /Page"))

        errors = _parse_errors(log)
        warnings = _parse_warnings(log)
        succeeded = bool(passes) and passes[-1].returncode == 0 and os.path.exists(pdf_path)
        return {
            "succeeded": succeeded,
            "engine": engine,
            "pages": pages,
            "pdf_bytes": os.path.getsize(pdf_path) if os.path.exists(pdf_path) else 0,
            "passes": len(passes),
            "timed_out": timed_out,
            "errors": errors,
            "warnings": warnings[:25],
            "warning_count": len(warnings),
            "log_tail": log[-3000:] if not succeeded else "",
            "labels": {
                "succeeded": {"kind": "computed", "detail": f"exit status of {engine} on your source"},
                "pages": {"kind": "computed", "detail": "read from the produced PDF"},
                "errors": {"kind": "computed", "detail": "parsed from the compiler log"},
            },
            "caveats": [
                "TeX runs on the machine hosting this server with shell escape disabled and file reads limited to the working directory. The hosted version should still run inside a container.",
                "Only text files can be supplied; real figures and fonts must be present on the server for \\includegraphics to resolve.",
            ],
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _parse_errors(log: str) -> list[dict]:
    errors = []
    seen = set()
    for line in log.splitlines():
        match = re.match(r"^(?:\./)?([A-Za-z0-9._-]+\.(?:tex|sty|cls|bbl)):(\d+):\s*(.+)$", line.strip())
        if match:
            key = (match.group(1), match.group(2), match.group(3)[:80])
            if key in seen:
                continue
            seen.add(key)
            errors.append({"file": match.group(1), "line": int(match.group(2)), "message": match.group(3).strip()})
        elif line.startswith("! "):
            msg = line[2:].strip()
            key = ("", "", msg[:80])
            if key in seen:
                continue
            seen.add(key)
            errors.append({"file": "", "line": None, "message": msg})
    return errors[:20]


def _parse_warnings(log: str) -> list[str]:
    out = []
    for line in log.splitlines():
        if "Warning" in line and not line.strip().startswith("("):
            clean = " ".join(line.split())
            if len(clean) > 12 and clean not in out:
                out.append(clean[:300])
    return out


DEPRECATED = {
    "\\bf": "use \\textbf{} or \\bfseries",
    "\\it": "use \\textit{} or \\itshape",
    "\\tt": "use \\texttt{} or \\ttfamily",
    "\\rm": "use \\textrm{} or \\rmfamily",
    "\\sc": "use \\textsc{} or \\scshape",
    "\\sl": "use \\textsl{} or \\slshape",
    "$$": "use \\[ ... \\] instead of $$ ... $$",
}


def lint_tex(source: str, bibtex: str | None = None) -> dict:
    if not source.strip():
        raise ToolError("Give the LaTeX source to lint.")
    lines = source.splitlines()
    issues: list[dict] = []

    def add(severity: str, line: int | None, code: str, message: str) -> None:
        issues.append({"severity": severity, "line": line, "code": code, "message": message})

    # strip comments for structural checks, keep line numbers
    stripped = []
    for raw in lines:
        out = []
        i = 0
        while i < len(raw):
            ch = raw[i]
            if ch == "\\" and i + 1 < len(raw):
                out.append(raw[i : i + 2])
                i += 2
                continue
            if ch == "%":
                break
            out.append(ch)
            i += 1
        stripped.append("".join(out))

    if not re.search(r"\\documentclass", source):
        add("error", None, "no-documentclass", "No \\documentclass found; the file will not compile on its own.")
    if "\\begin{document}" not in source:
        add("error", None, "no-begin-document", "No \\begin{document}.")

    # environments
    stack: list[tuple[str, int]] = []
    for idx, line in enumerate(stripped, start=1):
        for match in re.finditer(r"\\(begin|end)\{([^}]*)\}", line):
            kind, name = match.group(1), match.group(2).strip()
            if kind == "begin":
                stack.append((name, idx))
            else:
                if not stack:
                    add("error", idx, "unmatched-end", f"\\end{{{name}}} with no matching \\begin.")
                elif stack[-1][0] != name:
                    open_name, open_line = stack[-1]
                    add(
                        "error",
                        idx,
                        "environment-mismatch",
                        f"\\end{{{name}}} closes \\begin{{{open_name}}} opened on line {open_line}.",
                    )
                    stack.pop()
                else:
                    stack.pop()
    for name, line_no in stack:
        add("error", line_no, "unclosed-environment", f"\\begin{{{name}}} is never closed.")

    # braces and math, per line for locating
    depth = 0
    for idx, line in enumerate(stripped, start=1):
        depth += line.count("{") - line.count("}")
        if depth < 0:
            add("error", idx, "extra-brace", "More } than { up to this line.")
            depth = 0
        dollars = len(re.findall(r"(?<!\\)\$", line))
        if dollars % 2:
            add("warning", idx, "odd-dollar", "Odd number of $ on this line; check math delimiters.")

    # tables and packages
    uses_booktabs = re.search(r"\\(toprule|midrule|bottomrule)", source) is not None
    if uses_booktabs and not re.search(r"\\usepackage(\[[^\]]*\])?\{[^}]*booktabs", source):
        add("error", None, "missing-booktabs", "\\toprule/\\midrule used without \\usepackage{booktabs}.")
    if re.search(r"\\begin\{tabular\}", source) and re.search(r"(?<!\\)&", source) is None:
        add("warning", None, "tabular-no-amp", "A tabular environment has no unescaped & in the file.")

    # ampersands outside tabular
    in_tabular = 0
    for idx, line in enumerate(stripped, start=1):
        if re.search(r"\\begin\{(tabular|tabularx|longtable|array)\}", line):
            in_tabular += 1
        if re.search(r"\\end\{(tabular|tabularx|longtable|array)\}", line):
            in_tabular = max(0, in_tabular - 1)
            continue
        if in_tabular == 0 and re.search(r"(?<!\\)&", line):
            add("warning", idx, "ampersand-outside-tabular", "Unescaped & outside a table; use \\&.")

    # cites, refs, labels
    labels = set()
    for match in re.finditer(r"\\label\{([^}]*)\}", source):
        if match.group(1) in labels:
            add("warning", None, "duplicate-label", f"\\label{{{match.group(1)}}} is defined more than once.")
        labels.add(match.group(1))
    refs = set(re.findall(r"\\(?:ref|autoref|cref|Cref|eqref)\{([^}]*)\}", source))
    for ref in sorted(refs - labels):
        add("warning", None, "undefined-ref", f"\\ref{{{ref}}} has no matching \\label.")

    bib_keys = set()
    if bibtex:
        bib_keys = set(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", bibtex))
        if bib_keys:
            for key in sorted(set(re.findall(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]*)\}", source))):
                for one in [k.strip() for k in key.split(",")]:
                    if one and one not in bib_keys:
                        add("error", None, "undefined-citation", f"\\cite{{{one}}} is not in the supplied .bib.")

    # figures and tables without caption or label
    for match in re.finditer(r"\\begin\{(figure|table)\*?\}(.*?)\\end\{\1\*?\}", source, re.S):
        body = match.group(2)
        line_no = source[: match.start()].count("\n") + 1
        if "\\caption" not in body:
            add("warning", line_no, "float-without-caption", f"{match.group(1)} without \\caption.")
        if "\\label" not in body:
            add("warning", line_no, "float-without-label", f"{match.group(1)} without \\label; you cannot reference it.")

    # deprecated commands and line hygiene
    for idx, line in enumerate(stripped, start=1):
        for cmd, better in DEPRECATED.items():
            if cmd == "$$":
                if "$$" in line:
                    add("warning", idx, "double-dollar", f"$$ found; {better}.")
                continue
            if re.search(re.escape(cmd) + r"(?![a-zA-Z])", line):
                add("warning", idx, "deprecated-command", f"{cmd} is deprecated; {better}.")
        if line.rstrip().endswith("\\\\") and re.search(r"\\end\{", "\n".join(stripped[idx : idx + 1])):
            add("warning", idx, "break-before-end", "\\\\ immediately before \\end; remove it.")
        if len(line) > 200:
            add("note", idx, "long-line", f"{len(line)} characters on one line; hard to review and diff.")
        if "TODO" in line or "FIXME" in line:
            add("note", idx, "todo-marker", "TODO/FIXME left in the source.")

    counts = {
        "error": sum(1 for i in issues if i["severity"] == "error"),
        "warning": sum(1 for i in issues if i["severity"] == "warning"),
        "note": sum(1 for i in issues if i["severity"] == "note"),
    }
    return {
        "issues": issues,
        "counts": counts,
        "labels": {"issues": {"kind": "computed", "detail": "static analysis of the source you supplied; no compile"}},
        "caveats": [
            "A clean lint does not mean it compiles: only compile_latex proves that.",
            "Structural checks ignore comments, but a macro that expands to an environment can still fool them.",
        ],
    }


WORD_STRIP = re.compile(
    r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?|\\[^a-zA-Z]|\$[^$]*\$|%.*$|\{|\}|~",
    re.M,
)


def document_stats(source: str, limits: dict | None = None, words_per_page: int = 550) -> dict:
    if not source.strip():
        raise ToolError("Give the LaTeX source to measure.")
    body = source
    begin = body.find("\\begin{document}")
    if begin >= 0:
        body = body[begin + len("\\begin{document}") :]
    body = body.split("\\end{document}")[0]
    body = re.sub(r"\\begin\{(figure|table|equation|align|algorithm)\*?\}.*?\\end\{\1\*?\}", " ", body, flags=re.S)
    body = re.sub(r"%.*$", "", body, flags=re.M)
    text = WORD_STRIP.sub(" ", body)
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", text)]

    stats = {
        "words": len(words),
        "characters": len(re.sub(r"\s+", "", text)),
        "figures": len(re.findall(r"\\begin\{figure\*?\}", source)),
        "tables": len(re.findall(r"\\begin\{table\*?\}", source)),
        "tabulars": len(re.findall(r"\\begin\{tabular\*?\}", source)),
        "equations": len(re.findall(r"\\begin\{(equation|align|gather)\*?\}", source)),
        "inline_math": len(re.findall(r"(?<!\\)\$[^$]+\$", source)),
        "citations": len(re.findall(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{[^}]*\}", source)),
        "unique_cite_keys": len(
            {
                k.strip()
                for group in re.findall(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]*)\}", source)
                for k in group.split(",")
                if k.strip()
            }
        ),
        "labels": len(re.findall(r"\\label\{", source)),
        "sections": len(re.findall(r"\\(section|subsection|chapter)\*?\{", source)),
        "paragraphs": len([p for p in re.split(r"\n\s*\n", text) if p.strip()]),
        "estimated_pages": round(len(words) / max(1, int(words_per_page)), 2),
    }
    result = {
        "stats": stats,
        "labels": {
            "words": {"kind": "computed", "detail": "counted from the source with commands, math and floats removed"},
            "estimated_pages": {"kind": "computed", "detail": f"words / {words_per_page}; an estimate, not a rendered page count"},
        },
        "caveats": [
            "Word counts here approximate what a reader sees; captions, table cells and footnotes are excluded.",
            "Only compile_latex returns a real page count.",
        ],
    }
    if limits:
        checks = {}
        for key in ("words", "figures", "tables", "pages"):
            if key in limits and limits[key] is not None:
                actual = stats["estimated_pages"] if key == "pages" else stats[key]
                checks[key] = {
                    "limit": limits[key],
                    "actual": actual,
                    "ok": actual <= limits[key],
                    "basis": "estimated_pages" if key == "pages" else "computed",
                }
        result["limit_checks"] = checks
        result["within_limits"] = all(v["ok"] for v in checks.values()) if checks else None
    return result
