#!/usr/bin/env python3
"""Smoke tests for the Bibby MCP server.

    python3 tests/smoke_test.py            # offline tools only
    python3 tests/smoke_test.py --network  # also exercises the live sources

Exits non-zero on the first failure.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bibby_mcp.tools import BY_NAME  # noqa: E402
from bibby_mcp import tools as T  # noqa: E402

PASSED = []
FAILED = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"ok   {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def call(tool: str, args: dict) -> dict:
    return BY_NAME[tool]["handler"](args)


def offline() -> None:
    table = call("table_to_latex", {"rows": [["Model", "F1"], ["Ours", "0.91"]], "caption": "Test & results", "label": "res"})
    latex = table["latex"]
    check("table builds", latex.startswith("\\begin{table}") and "\\toprule" in latex)
    check("table escapes", "Test \\& results" in latex, latex)
    check("table alignment inferred", table["alignment"] == "lr", table["alignment"])

    err = call("explain_latex_error", {"log": "! Undefined control sequence.\nl.12 \\foo"})
    check("error matched", err["matched"] and err["diagnoses"][0]["line"] == 12)

    err2 = call("explain_latex_error", {"log": "something entirely unknown"})
    check("error unmatched is graceful", err2["matched"] is False)

    catalog = call("dataset_catalog", {"query": "citation"})
    check("catalog filters", catalog["count"] >= 1 and all("citation" in json.dumps(d).lower() for d in catalog["datasets"]))

    bib = "@article{a, title={One}, journal={J}, year={2020}} @article{a, title={Two}, journal={J}, year={2021}}"
    checked = call("check_bibliography", {"bibtex": bib, "verify_dois": False})
    check("bib parses", checked["entries"] == 2)
    check("bib duplicate key", any("duplicate citation key" in i["message"] for i in checked["issues"]))
    check("bib missing author", any(i["field"] == "author" for i in checked["issues"]))

    lint = call("lint_latex", {"source": "\\documentclass{article}\n\\begin{document}\n\\begin{itemize}\n\\toprule\n\\end{document}"})
    codes = {i["code"] for i in lint["issues"]}
    check("lint finds unclosed environment", "unclosed-environment" in codes, str(codes))
    check("lint finds booktabs without package", "missing-booktabs" in codes, str(codes))

    stats = call("document_stats", {"source": "\\documentclass{article}\n\\begin{document}\nOne two three four five.\n\\end{document}", "limits": {"words": 4}})
    check("stats counts words", stats["stats"]["words"] == 5, str(stats["stats"]))
    check("stats checks limits", stats["within_limits"] is False)

    fig = call("render_diagram", {"spec": {"type": "flow", "nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}], "edges": [{"from": "a", "to": "b"}]}})
    check("diagram returns svg", fig["svg"].startswith("<svg") and "arrow" in fig["svg"])
    check("diagram has size", fig["width"] > 100 and fig["height"] > 100)

    chart = call("render_diagram", {"spec": {"type": "bar", "labels": ["x", "y"], "series": [{"name": "s", "values": [1, 2]}]}})
    check("chart returns svg", chart["svg"].startswith("<svg"))

    ctx = T.map_citation_row({"sentence": "Tables are slow to build.", "section": "Results", "paper_title": "A Paper",
                              "doi": "10.1/x", "pmcid": "PMC1", "journal": "J", "year": "2024-01-01 00:00:00",
                              "ref_title": "Cited Work", "ref_first_author": "Doe, J", "ref_journal": "K",
                              "ref_year": "2020", "ref_doi": "10.2/y", "ref_raw": "Doe 2020"})
    check("citation row maps", ctx["sentence"].startswith("Tables") and ctx["cites"]["doi"] == "10.2/y" and ctx["citing_paper"]["year"] == "2024-01-01")

    rel = T.map_related_row({"arxiv_id": "2401.1", "paper_title": "P", "section_title": "Related Work",
                             "section_text": "word " * 40, "n_cite": 12, "n_words": 40})
    check("related row uses dataset counts", rel["citations"] == 12 and rel["words"] == 40)

    sec = T.map_section_row({"section_title": "Introduction", "section_path": "1", "depth": 1,
                             "section_text": "word " * 100, "n_citations": 7, "n_paragraphs": 3})
    check("section row maps", sec["citations"] == 7 and sec["words"] == 100 and sec["depth"] == 1)

    ven = T.map_venue_row({"venue": "NeurIPS", "single_column_mm": "88.0", "double_column_mm": 181.0,
                           "photo_dpi": "300", "min_font_pt": 8, "spec_quote": "figures must be 300 dpi",
                           "spec_source_url": "https://example.org/kit"})
    check("venue row maps", ven["single_column_mm"] == 88.0 and ven["photo_dpi"] == 300 and ven["source_url"].startswith("https://"))

    ref = T.map_reference_row({"citing_doi": "10.1/a", "ref_has_doi": True, "target_found": False,
                               "ref_article_title": "X", "target_title": "Y", "resolution": "unresolved"})
    check("reference row maps", ref["ref_has_doi"] is True and ref["target_found"] is False)

    pair = T.map_refpair_row({"gold_doi": "10.3/z", "gold_title": "T", "gold_year": "2019",
                              "ref_string": "Someone 2019", "asserted_by": "publisher"})
    check("refpair row maps", pair["doi"] == "10.3/z" and pair["year"] == "2019")

    for tool in BY_NAME.values():
        schema = tool["inputSchema"]
        check(f"schema {tool['name']}", schema.get("type") == "object" and "properties" in schema)


def protocol() -> None:
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "table_to_latex", "arguments": {"rows": [["a", "b"]]}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
    ]
    stdin = "\n".join(json.dumps(m) for m in messages) + "\n"
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "server.py")],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=90,
    )
    out = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    by_id = {m.get("id"): m for m in out}
    check("stdio handshake", by_id.get(1, {}).get("result", {}).get("serverInfo", {}).get("name") == "bibby-mcp")
    check("stdio tools list", len(by_id.get(2, {}).get("result", {}).get("tools", [])) == len(BY_NAME))
    check("stdio tool call", by_id.get(3, {}).get("result", {}).get("isError") is False)
    check("unknown tool is an error result", by_id.get(4, {}).get("result", {}).get("isError") is True)


def network() -> None:
    found = call("search_papers", {"query": "table to LaTeX generation", "limit": 4})
    check("search returns records", found["count"] >= 1, json.dumps(found)[:200])
    check("search records have titles", all(r["title"] for r in found["results"]))

    bib = call("get_bibtex", {"identifier": "10.1145/3292500.3330701"})
    check("doi resolves to bibtex", bib["bibtex"].startswith("@"), bib["bibtex"][:80])

    ax = call("get_bibtex", {"identifier": "2401.01234"})
    check("arxiv resolves to bibtex", "eprint" in ax["bibtex"])

    verified = call("verify_reference", {"entry": "@article{k, title={Optuna: A Next-generation Hyperparameter Optimization Framework}, author={Akiba, Takuya and Sano, Shotaro and Yanase, Toshihiko and Ohta, Takeru and Koyama, Masanori}, year={2019}, doi={10.1145/3292500.3330701}}"})
    check("verify returns source record", verified["authoritative"]["doi"].lower() == "10.1145/3292500.3330701")
    check("verify verdict", verified["verdict"] in ("matches the source record", "differs in a field that matters", "matches, with wording differences only"))

    resolved = call("resolve_reference_string", {"reference": "Akiba T, Sano S, Yanase T, et al. Optuna: a next-generation hyperparameter optimization framework. KDD 2019."})
    check("resolve finds a doi", bool(resolved["resolved"]) and resolved["confidence"] in ("high", "medium"))

    if shutil.which("pdflatex"):
        compiled = call("compile_latex", {"source": "\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}"})
        check("compile succeeds", compiled["succeeded"] is True, json.dumps(compiled)[:300])
        check("compile reports pages", compiled["pages"] == 1)
        broken = call("compile_latex", {"source": "\\documentclass{article}\n\\begin{document}\n\\thisIsNotACommand\n\\end{document}"})
        check("compile reports a real error", broken["succeeded"] is False and bool(broken["errors"]))

    anatomy = call("latex_anatomy", {"package": "booktabs", "sample": 100})
    check("anatomy aggregates", anatomy["papers_matched"] >= 1 and anatomy["medians"]["n_cite"] is not None)


def main() -> int:
    offline()
    protocol()
    if "--network" in sys.argv:
        network()
    print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
