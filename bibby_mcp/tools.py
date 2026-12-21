"""The tools Bibby exposes over MCP.

Every tool is read-only. None of them spends money, AI credits or a compile.
Numbers are labelled with how they were produced: "live" (fetched from a source
that owns the fact), "sampled" (computed over a stated number of rows), or
"catalog" (quoted from a dataset card).
"""

from __future__ import annotations

import html
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

from . import hf
from .core import ToolError, get_json, get_text, label, median, norm_title, pct, q

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")

CROSSREF_MAILTO = os.environ.get("CROSSREF_MAILTO", "research@trybibby.com")
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.I)
ARXIV_RE = re.compile(r"(\d{4}\.\d{4,5})(v\d+)?$")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _clean(text) -> str:
    return " ".join(html.unescape(str(text or "")).split())


def _first(value):
    if isinstance(value, list):
        return value[0] if value else ""
    return value or ""


def _year_from_crossref(item: dict):
    parts = (item.get("issued") or {}).get("date-parts") or [[None]]
    try:
        return int(parts[0][0])
    except (TypeError, ValueError, IndexError):
        return None


def _crossref_results(query: str, limit: int, year_from=None, year_to=None) -> list[dict]:
    params = {
        "query.title": query,
        "rows": max(5, min(limit * 3, 60)),
        "sort": "score",
        "order": "desc",
        "mailto": CROSSREF_MAILTO,
    }
    filters = []
    if year_from:
        filters.append(f"from-pub-date:{int(year_from)}-01-01")
    if year_to:
        filters.append(f"until-pub-date:{int(year_to)}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
    data = get_json(url)
    items = (data.get("message") or {}).get("items", [])
    if len(items) < 3:
        params.pop("query.title", None)
        params["query.bibliographic"] = query
        data = get_json("https://api.crossref.org/works?" + urllib.parse.urlencode(params))
    junk = {"component", "peer-review", "grant", "dataset", "other", "report"}
    out = []
    for item in (data.get("message") or {}).get("items", []):
        title = _clean(_first(item.get("title")))
        if not title:
            continue
        if re.match(r"^(table|figure|fig\.?)\s*\d", title, re.I):
            continue
        if item.get("type") in junk and not (item.get("author") or []):
            continue
        doi = item.get("DOI") or ""
        authors = []
        for a in item.get("author") or []:
            name = " ".join(x for x in [a.get("given", ""), a.get("family", "")] if x).strip()
            if name:
                authors.append(name)
        out.append(
            {
                "source": "crossref",
                "title": title,
                "authors": authors[:12],
                "year": _year_from_crossref(item),
                "venue": _clean(_first(item.get("container-title"))),
                "publisher": _clean(item.get("publisher")),
                "type": item.get("type"),
                "doi": doi,
                "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else ""),
                "cited_by": item.get("is-referenced-by-count"),
            }
        )
    return out


def _arxiv_results(query: str, limit: int, year_from=None, year_to=None) -> list[dict]:
    params = {
        "search_query": f'all:"{query}"',
        "start": 0,
        "max_results": max(1, min(limit, 40)),
    }
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(params)
    xml = get_text(url, "application/atom+xml")
    if "<entry>" not in xml and len(query.split()) > 1:
        params["search_query"] = f"all:{query}"
        xml = get_text("https://export.arxiv.org/api/query?" + urllib.parse.urlencode(params), "application/atom+xml")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise ToolError("arXiv returned a response this tool could not parse.") from None
    out = []
    for entry in root.findall("a:entry", ATOM):
        raw_id = _clean((entry.findtext("a:id", default="", namespaces=ATOM)))
        arxiv_id = raw_id.rsplit("/abs/", 1)[-1] if "/abs/" in raw_id else raw_id.rsplit("/", 1)[-1]
        published = _clean(entry.findtext("a:published", default="", namespaces=ATOM))
        year = int(published[:4]) if published[:4].isdigit() else None
        if year_from and year and year < int(year_from):
            continue
        if year_to and year and year > int(year_to):
            continue
        authors = [_clean(a.findtext("a:name", default="", namespaces=ATOM)) for a in entry.findall("a:author", ATOM)]
        doi = _clean(entry.findtext("arxiv:doi", default="", namespaces=ATOM))
        journal = _clean(entry.findtext("arxiv:journal_ref", default="", namespaces=ATOM))
        out.append(
            {
                "source": "arxiv",
                "title": _clean(entry.findtext("a:title", default="", namespaces=ATOM)),
                "authors": authors[:12],
                "year": year,
                "venue": journal or "arXiv",
                "type": "preprint",
                "doi": doi,
                "arxiv_id": arxiv_id,
                "url": f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else raw_id,
                "abstract": _clean(entry.findtext("a:summary", default="", namespaces=ATOM))[:600],
            }
        )
    return out


def _dedupe(records: list[dict]) -> list[dict]:
    seen: dict[str, int] = {}
    out: list[dict] = []
    for rec in records:
        keys = []
        if rec.get("doi"):
            keys.append("doi:" + rec["doi"].lower())
        if rec.get("title"):
            keys.append("t:" + norm_title(rec["title"]))
        hit = next((seen[k] for k in keys if k in seen), None)
        if hit is None:
            out.append(rec)
            for k in keys:
                seen[k] = len(out) - 1
        else:
            existing = out[hit]
            for field in ("doi", "arxiv_id", "cited_by", "abstract", "venue"):
                if not existing.get(field) and rec.get(field):
                    existing[field] = rec[field]
    return out


def _interleave(records: list[dict], limit: int) -> list[dict]:
    """Take one record per source in turn so one backend cannot crowd out the other."""
    buckets: dict[str, list[dict]] = {}
    for rec in records:
        buckets.setdefault(rec.get("source", "?"), []).append(rec)
    out: list[dict] = []
    while len(out) < limit and any(buckets.values()):
        for source in list(buckets):
            if buckets[source]:
                out.append(buckets[source].pop(0))
                if len(out) >= limit:
                    break
    return _dedupe(out)


# --------------------------------------------------------------------------- #
# literature + citations
# --------------------------------------------------------------------------- #

def search_papers(args: dict) -> dict:
    query = _clean(args.get("query"))
    if not query:
        raise ToolError("Give a query, for example 'citation graph construction'.")
    limit = int(args.get("limit") or 10)
    year_from = args.get("year_from")
    year_to = args.get("year_to")
    sources = args.get("sources") or ["crossref", "arxiv"]
    if isinstance(sources, str):
        sources = [s.strip() for s in sources.split(",") if s.strip()]

    records: list[dict] = []
    errors: list[str] = []
    if "crossref" in sources:
        try:
            records.extend(_crossref_results(query, limit, year_from, year_to))
        except ToolError as exc:
            errors.append(f"crossref: {exc}")
    if "arxiv" in sources:
        try:
            records.extend(_arxiv_results(query, limit, year_from, year_to))
        except ToolError as exc:
            errors.append(f"arxiv: {exc}")
    if not records and errors:
        raise ToolError("; ".join(errors))

    citable = [r for r in records if r.get("doi") or r.get("arxiv_id")]
    merged = _interleave(citable, limit)
    return {
        "query": query,
        "count": len(merged),
        "results": merged,
        "labels": {
            "results": label("live", "Crossref works API and arXiv Atom API, fetched now"),
            "cited_by": label("live", "Crossref is-referenced-by-count where present"),
        },
        "caveats": [
            "Crossref and arXiv coverage differ; a missing DOI does not mean a paper is not real.",
            "Use get_bibtex on a DOI or arXiv id before citing anything.",
        ]
        + ([f"partial: {e}" for e in errors] if errors else []),
    }


def get_bibtex(args: dict) -> dict:
    raw = _clean(args.get("identifier"))
    if not raw:
        raise ToolError("Give a DOI (10.xxxx/...) or an arXiv id (2401.01234).")
    raw = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:|arxiv:|https?://arxiv\.org/abs/)", "", raw, flags=re.I)

    doi_match = DOI_RE.search(raw)
    if doi_match:
        doi = doi_match.group(0).rstrip(".,;)")
        url = "https://api.crossref.org/v1/works/" + urllib.parse.quote(doi, safe="") + "/transform"
        try:
            bib = get_text(url, "application/x-bibtex")
        except ToolError as exc:
            raise ToolError(
                f"Crossref could not return BibTeX for {doi} ({exc}). This tool never writes an "
                "entry from memory, so check the DOI or paste the record you want cited."
            ) from None
        bib = html.unescape(bib).strip()
        if not bib.startswith("@"):
            raise ToolError(f"Crossref returned no BibTeX entry for {doi}.")
        meta = get_json("https://api.crossref.org/works/" + urllib.parse.quote(doi, safe=""))
        msg = (meta or {}).get("message", {})
        return {
            "identifier": doi,
            "bibtex": bib,
            "source": label("live", "Crossref content negotiation for this DOI"),
            "record": {
                "title": _clean(_first(msg.get("title"))),
                "venue": _clean(_first(msg.get("container-title"))),
                "year": _year_from_crossref(msg),
                "type": msg.get("type"),
                "url": f"https://doi.org/{doi}",
            },
        }

    arxiv_id = raw
    match = ARXIV_RE.search(arxiv_id)
    if match:
        arxiv_id = match.group(1) + (match.group(2) or "")
    if not re.match(r"^\d{4}\.\d{4,5}(v\d+)?$", arxiv_id):
        raise ToolError("That is neither a DOI nor an arXiv id. Paste one or the full citation.")
    xml = get_text(
        "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"id_list": arxiv_id}),
        "application/atom+xml",
    )
    root = ET.fromstring(xml)
    entry = root.find("a:entry", ATOM)
    if entry is None:
        raise ToolError(f"arXiv has no record for {arxiv_id}.")
    title = _clean(entry.findtext("a:title", default="", namespaces=ATOM))
    authors = [_clean(a.findtext("a:name", default="", namespaces=ATOM)) for a in entry.findall("a:author", ATOM)]
    published = _clean(entry.findtext("a:published", default="", namespaces=ATOM))
    year = published[:4]
    doi = _clean(entry.findtext("arxiv:doi", default="", namespaces=ATOM))
    primary = ""
    pc = entry.find("arxiv:primary_category", ATOM)
    if pc is not None:
        primary = pc.get("term", "")
    family = re.sub(r"[^A-Za-z]", "", (authors[0].split()[-1] if authors else "arxiv"))
    key = f"{family}{year}arxiv"
    fields = [
        f"  author = {{{' and '.join(authors)}}}," if authors else None,
        f"  title = {{{title}}},",
        f"  year = {{{year}}},",
        f"  eprint = {{{arxiv_id.split('v')[0]}}},",
        "  archivePrefix = {arXiv},",
        f"  primaryClass = {{{primary}}}," if primary else None,
        f"  doi = {{{doi}}}," if doi else None,
        f"  url = {{https://arxiv.org/abs/{arxiv_id}}},",
    ]
    bib = "@misc{" + key + ",\n" + "\n".join(f for f in fields if f) + "\n}"
    return {
        "identifier": arxiv_id,
        "bibtex": bib,
        "source": label("live", "fields taken from the arXiv API record, not from a model"),
        "record": {"title": title, "authors": authors, "year": year, "url": f"https://arxiv.org/abs/{arxiv_id}"},
    }


ENTRY_REQUIRED = {
    "article": ["author", "title", "journal", "year"],
    "inproceedings": ["author", "title", "booktitle", "year"],
    "conference": ["author", "title", "booktitle", "year"],
    "book": ["title", "publisher", "year"],
    "incollection": ["author", "title", "booktitle", "year"],
    "phdthesis": ["author", "title", "school", "year"],
    "mastersthesis": ["author", "title", "school", "year"],
    "techreport": ["author", "title", "institution", "year"],
    "misc": ["title"],
    "unpublished": ["author", "title", "note"],
}


def _parse_bib(text: str) -> list[dict]:
    entries: list[dict] = []
    i = 0
    n = len(text)
    while i < n:
        at = text.find("@", i)
        if at < 0:
            break
        head = re.match(r"@(\w+)\s*([{(])", text[at:])
        if not head:
            i = at + 1
            continue
        etype = head.group(1).lower()
        if etype in ("comment", "string", "preamble"):
            i = at + head.end()
            continue
        body_start = at + head.end()
        depth = 1
        k = body_start
        while k < n and depth > 0:
            ch = text[k]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            k += 1
        body = text[body_start : k - 1]
        entries.append(_parse_entry(etype, body))
        i = k
    return entries


def _split_fields(body: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    in_quote = False
    buf = []
    for ch in body:
        if ch == '"' and depth == 0:
            in_quote = not in_quote
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "," and depth == 0 and not in_quote:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return parts


def _parse_entry(etype: str, body: str) -> dict:
    chunks = _split_fields(body)
    key = ""
    fields: dict[str, str] = {}
    for idx, chunk in enumerate(chunks):
        chunk = chunk.strip()
        if not chunk:
            continue
        if idx == 0 and "=" not in chunk:
            key = chunk
            continue
        if "=" not in chunk:
            continue
        name, value = chunk.split("=", 1)
        name = name.strip().lower()
        value = value.strip()
        if value.startswith("{") and value.endswith("}"):
            value = value[1:-1]
        elif value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        fields[name] = " ".join(value.split())
    return {"type": etype, "key": key, "fields": fields}


def check_bibliography(args: dict) -> dict:
    text = args.get("bibtex") or ""
    if not text.strip():
        raise ToolError("Paste the contents of the .bib file to check.")
    verify = args.get("verify_dois", True)
    entries = _parse_bib(text)
    if not entries:
        raise ToolError("No BibTeX entries found. Expected something like @article{key, ...}.")

    issues: list[dict] = []
    keys: dict[str, int] = {}
    dois: dict[str, list[str]] = {}
    for entry in entries:
        key = entry["key"] or "(no key)"
        keys[key] = keys.get(key, 0) + 1
        fields = entry["fields"]
        for required in ENTRY_REQUIRED.get(entry["type"], ["title"]):
            if not fields.get(required):
                issues.append(
                    {
                        "severity": "error",
                        "key": key,
                        "field": required,
                        "message": f"@{entry['type']} is missing {required}",
                    }
                )
        doi = DOI_RE.search(fields.get("doi", ""))
        if fields.get("doi") and not doi:
            issues.append({"severity": "error", "key": key, "field": "doi", "message": "doi is not a DOI"})
        if doi:
            dois.setdefault(doi.group(0).lower(), []).append(key)
        year = fields.get("year", "")
        if year and not re.match(r"^\d{4}[a-z]?$", year):
            issues.append({"severity": "warning", "key": key, "field": "year", "message": f"year '{year}' is not YYYY"})
        if not fields.get("year"):
            issues.append({"severity": "warning", "key": key, "field": "year", "message": "no year"})
        if fields.get("url") and not fields.get("url", "").startswith(("http://", "https://")):
            issues.append({"severity": "warning", "key": key, "field": "url", "message": "url does not start with http"})

    for key, count in keys.items():
        if count > 1:
            issues.append(
                {"severity": "error", "key": key, "field": "key", "message": f"duplicate citation key ({count}x)"}
            )
    for doi, owners in dois.items():
        if len(owners) > 1:
            issues.append(
                {
                    "severity": "error",
                    "key": ", ".join(owners),
                    "field": "doi",
                    "message": f"same DOI cited {len(owners)} times",
                }
            )

    verified: list[dict] = []
    if verify and dois:
        for doi in list(dois)[:25]:
            try:
                meta = get_json(
                    "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="") + f"?mailto={q(CROSSREF_MAILTO)}"
                )
                msg = (meta or {}).get("message", {})
                registered = _clean(_first(msg.get("title")))
                owner = dois[doi][0]
                local = entries[[e["key"] for e in entries].index(owner)]["fields"].get("title", "") if owner in [e["key"] for e in entries] else ""
                overlap = 0.0
                if registered and local:
                    a = set(norm_title(registered).split())
                    b = set(norm_title(local).split())
                    overlap = round(len(a & b) / max(1, len(a | b)), 2)
                verified.append(
                    {
                        "doi": doi,
                        "key": owner,
                        "registered_title": registered,
                        "title_overlap": overlap,
                        "status": "matches" if overlap >= 0.6 else "check",
                    }
                )
                if overlap and overlap < 0.6:
                    issues.append(
                        {
                            "severity": "warning",
                            "key": owner,
                            "field": "title",
                            "message": f"title differs from the DOI's registered title: '{registered}'",
                        }
                    )
            except ToolError as exc:
                verified.append({"doi": doi, "key": dois[doi][0], "status": "unresolved", "detail": str(exc)})

    return {
        "entries": len(entries),
        "unique_keys": len(keys),
        "issues": issues,
        "errors": sum(1 for i in issues if i["severity"] == "error"),
        "warnings": sum(1 for i in issues if i["severity"] == "warning"),
        "doi_verification": verified,
        "labels": {
            "structure": label("live", "parsed from the .bib text you supplied"),
            "doi_verification": label("live", "Crossref works API, first 25 DOIs"),
        },
        "caveats": [
            "BibTeX parsing here is structural, not a full BibTeX implementation; unusual macros are skipped.",
            "A DOI that resolves proves the record exists, not that it supports the sentence citing it.",
        ],
    }


# --------------------------------------------------------------------------- #
# the BibbyResearch corpus
#
# Field names below come from the dataset schemas as published on Hugging Face:
#   pmc-citation-contexts      pmcid doi pmid paper_title journal year section
#                              sentence ref_id ref_title ref_first_author
#                              ref_journal ref_year ref_doi ref_pmid ref_raw license
#   arxiv-related-work         arxiv_id paper_title license section_title
#                              section_text n_cite n_words
#   pmc-paper-sections         pmcid doi journal year paper_title abstract
#                              section_title section_path depth n_citations
#                              n_paragraphs section_text license
#   venue-figure-specs         venue venue_type discipline publisher
#                              publisher_family single_column_mm double_column_mm
#                              max_width_mm photo_dpi min_px_single_width min_font_pt
#                              max_height_mm spec_source_url spec_quote spec_date
#   crossref-citation-formatting
#                              citing_doi citing_title citing_journal citing_year
#                              citing_publisher ref_has_doi ref_doi_deposited
#                              ref_structured ref_unstructured ref_article_title
#                              ref_journal_title ref_author ref_year resolution
#                              target_found target_doi target_title target_journal
#                              target_year
#   refpairs-1m                ref_string ref_string_source gold_doi asserted_by
#                              source_doi source_type gold_title gold_year
#                              gold_container gold_author ref_has_doi ref_words
#   plos-peer-review           doi kind round_label date author decision text n_words
# --------------------------------------------------------------------------- #

def _num(value):
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _txt(value, limit: int = 900) -> str:
    return _clean(value)[:limit]


def map_citation_row(row: dict) -> dict:
    """One citation-context row: the sentence, the paper that wrote it, the work it cites."""
    return {
        "sentence": _txt(row.get("sentence")),
        "section": _txt(row.get("section"), 120),
        "citing_paper": {
            "title": _txt(row.get("paper_title"), 300),
            "doi": row.get("doi") or "",
            "pmcid": row.get("pmcid") or "",
            "journal": row.get("journal") or "",
            "year": str(row.get("year") or "")[:10],
        },
        "cites": {
            "title": _txt(row.get("ref_title"), 300),
            "first_author": _txt(row.get("ref_first_author"), 120),
            "journal": _txt(row.get("ref_journal"), 160),
            "year": str(row.get("ref_year") or "")[:12],
            "doi": row.get("ref_doi") or "",
            "raw": _txt(row.get("ref_raw"), 400),
        },
    }


def citation_contexts(args: dict) -> dict:
    query = _clean(args.get("query"))
    if not query:
        raise ToolError("Give the claim or phrase you want to see cited, for example 'table generation is slow'.")
    limit = int(args.get("limit") or 8)
    found = hf.search("BibbyResearch/pmc-citation-contexts", query, limit)
    matches = [map_citation_row(r) for r in found["rows"]]
    cited = [m["cites"]["title"] for m in matches if m["cites"]["title"]]
    return {
        "query": query,
        "matches": matches,
        "distinct_works_cited": len(set(cited)),
        "dataset": found["dataset"],
        "labels": {
            "matches": label("live", f"full-text search over {found['dataset']}, {found['num_rows_total']} rows")
        },
        "caveats": [
            "These are how published PMC papers cite work, not a verdict on your claim.",
            "Search returns the best lexical matches, not a random sample.",
        ],
    }


def map_related_row(row: dict) -> dict:
    text = _txt(row.get("section_text"), 2000)
    return {
        "paper": _txt(row.get("paper_title"), 250),
        "arxiv_id": row.get("arxiv_id") or "",
        "section_title": _txt(row.get("section_title"), 120),
        "opening": text[:700],
        "words": int(_num(row.get("n_words")) or len(text.split())),
        "citations": int(_num(row.get("n_cite")) or _cite_count(text)),
        "license": row.get("license") or "",
    }


def related_work_examples(args: dict) -> dict:
    topic = _clean(args.get("topic"))
    if not topic:
        raise ToolError("Give a topic, for example 'diffusion models for molecule design'.")
    limit = int(args.get("limit") or 5)
    found = hf.search("BibbyResearch/arxiv-related-work", topic, limit)
    examples = [map_related_row(r) for r in found["rows"]]
    words = [e["words"] for e in examples]
    cites = [e["citations"] for e in examples]
    return {
        "topic": topic,
        "examples": examples,
        "summary": {
            "matched_sections": len(examples),
            "median_words": median(words),
            "median_citations": median(cites),
            "citations_per_100_words": round(100.0 * sum(cites) / max(1, sum(words)), 1) if words else None,
        },
        "labels": {
            "summary": label("live", "computed over the search matches returned now"),
            "words": label("catalog", "n_words and n_cite are dataset columns, not recomputed"),
        },
        "caveats": ["Use these as shape and density references, not as sources to cite."],
    }


def map_section_row(row: dict) -> dict:
    text = _txt(row.get("section_text"), 4000)
    words = len(text.split())
    return {
        "section": _txt(row.get("section_title"), 120),
        "path": _txt(row.get("section_path"), 200),
        "depth": int(_num(row.get("depth")) or 1),
        "paper": _txt(row.get("paper_title"), 250),
        "journal": row.get("journal") or "",
        "year": str(row.get("year") or "")[:10],
        "words": words,
        "citations": int(_num(row.get("n_citations")) or 0),
        "paragraphs": int(_num(row.get("n_paragraphs")) or 0),
    }


def section_patterns(args: dict) -> dict:
    section = _clean(args.get("section") or "introduction")
    limit = int(args.get("limit") or 25)
    found = hf.search("BibbyResearch/pmc-paper-sections", section, limit)
    rows = [map_section_row(r) for r in found["rows"] if _clean(r.get("section_text"))]
    words = [r["words"] for r in rows]
    cites = [r["citations"] for r in rows]
    depths: dict[str, int] = {}
    for row in rows:
        depths[str(row["depth"])] = depths.get(str(row["depth"]), 0) + 1
    return {
        "section": section,
        "summary": {
            "sections_measured": len(rows),
            "median_words": median(words),
            "median_citations": median(cites),
            "citations_per_100_words": round(100.0 * sum(cites) / max(1, sum(words)), 1) if words else None,
            "sections_citing_nothing": sum(1 for c in cites if c == 0),
        },
        "depth_distribution": depths,
        "examples": [{"section": r["section"], "words": r["words"], "citations": r["citations"]} for r in rows[:5]],
        "labels": {"summary": label("live", "computed over the search matches returned now")},
        "caveats": [
            "This measures the sections that matched the search, so it is a sample of matching text, not a random sample of papers.",
        ],
    }


def map_venue_row(row: dict) -> dict:
    def mm(key):
        value = _num(row.get(key))
        return None if value is None else round(value, 1)

    return {
        "venue": row.get("venue") or "",
        "type": row.get("venue_type") or "",
        "publisher": row.get("publisher") or "",
        "single_column_mm": mm("single_column_mm"),
        "double_column_mm": mm("double_column_mm"),
        "max_width_mm": mm("max_width_mm"),
        "max_height_mm": mm("max_height_mm"),
        "photo_dpi": int(_num(row.get("photo_dpi")) or 0) or None,
        "min_font_pt": int(_num(row.get("min_font_pt")) or 0) or None,
        "min_px_single_width": int(_num(row.get("min_px_single_width")) or 0) or None,
        "quote": _txt(row.get("spec_quote"), 300),
        "source_url": row.get("spec_source_url") or "",
        "date": str(row.get("spec_date") or "")[:10],
    }


def venue_requirements(args: dict) -> dict:
    venue = _clean(args.get("venue"))
    if not venue:
        raise ToolError("Give a venue or journal name, for example 'NeurIPS' or 'IEEE Transactions on Robotics'.")
    limit = int(args.get("limit") or 6)
    found = hf.search("BibbyResearch/venue-figure-specs", venue, limit)
    venues = [map_venue_row(r) for r in found["rows"]]
    return {
        "venue": venue,
        "venues": venues,
        "labels": {
            "venues": label("live", f"search over {found['dataset']} ({found['num_rows_total']} venue rows)"),
            "source_url": label("catalog", "the URL the spec was read from when the dataset was built"),
        },
        "caveats": [
            "Check the venue's current author kit before submitting; the dataset records what was measured, with a quote and a source URL, not a promise.",
        ],
    }


def map_reference_row(row: dict) -> dict:
    return {
        "citing_doi": row.get("citing_doi") or "",
        "citing_title": _txt(row.get("citing_title"), 200),
        "publisher": row.get("citing_publisher") or "",
        "year": int(_num(row.get("citing_year")) or 0) or None,
        "ref_has_doi": bool(row.get("ref_has_doi")),
        "ref_doi": row.get("ref_doi_deposited") or "",
        "ref_structured": bool(row.get("ref_structured")),
        "ref_title": _txt(row.get("ref_article_title"), 200),
        "target_title": _txt(row.get("target_title"), 200),
        "target_found": bool(row.get("target_found")),
        "resolution": row.get("resolution") or "",
    }


def reference_style_report(args: dict) -> dict:
    query = _clean(args.get("query") or args.get("style") or "")
    if not query:
        raise ToolError("Give a publisher, style or field to look at, for example 'Elsevier' or 'page ranges'.")
    limit = int(args.get("limit") or 40)
    found = hf.search("BibbyResearch/crossref-citation-formatting", query, limit)
    rows = [map_reference_row(r) for r in found["rows"]]
    total = len(rows)
    with_doi = sum(1 for r in rows if r["ref_has_doi"])
    resolved = sum(1 for r in rows if r["target_found"])
    structured = sum(1 for r in rows if r["ref_structured"])
    title_differs = sum(
        1
        for r in rows
        if r["ref_title"] and r["target_title"] and _overlap(r["ref_title"], r["target_title"]) < 0.6
    )
    publishers: dict[str, int] = {}
    for row in rows:
        key = row["publisher"] or "unknown"
        publishers[key] = publishers.get(key, 0) + 1
    return {
        "query": query,
        "sample": {
            "references": total,
            "with_deposited_doi_pct": pct(with_doi, total),
            "structured_pct": pct(structured, total),
            "resolved_to_a_record_pct": pct(resolved, total),
            "title_disagrees_pct": pct(title_differs, total),
        },
        "publishers_in_sample": dict(sorted(publishers.items(), key=lambda kv: kv[1], reverse=True)[:8]),
        "examples": rows[:6],
        "labels": {"sample": label("live", "computed over the search matches returned now, not the whole dataset")},
        "caveats": [
            "Percentages describe the rows this search returned, so they shift with the query.",
            "A disagreement means the deposited reference and the resolved record differ; it does not say which is right.",
        ],
    }


def map_refpair_row(row: dict) -> dict:
    return {
        "doi": row.get("gold_doi") or "",
        "title": _txt(row.get("gold_title"), 250),
        "year": str(row.get("gold_year") or "")[:8],
        "container": _txt(row.get("gold_container"), 160),
        "author": _txt(row.get("gold_author"), 120),
        "reference_string": _txt(row.get("ref_string"), 500),
        "asserted_by": row.get("asserted_by") or "",
        "ref_has_doi": bool(row.get("ref_has_doi")),
    }


def latex_anatomy(args: dict) -> dict:
    package = _clean(args.get("package") or "").lower()
    document_class = _clean(args.get("document_class") or "").lower()
    query = _clean(args.get("query") or "").lower()
    sample_n = max(50, min(int(args.get("sample") or 300), 900))
    rows = hf.sample("BibbyResearch/arxiv-latex-anatomy", sample_n, config="papers", split="train")
    if not rows:
        raise ToolError("The LaTeX anatomy dataset returned no rows.")

    def keep(row: dict) -> bool:
        if package:
            pkgs = [str(p).lower() for p in (row.get("packages") or [])]
            if package not in pkgs:
                return False
        if document_class and str(row.get("document_class", "")).lower() != document_class:
            return False
        if query and query not in str(row.get("title", "")).lower():
            return False
        return True

    selected = [r for r in rows if keep(r)]
    if not selected:
        return {
            "filters": {"package": package, "document_class": document_class, "query": query},
            "papers_matched": 0,
            "sampled": len(rows),
            "labels": {"sampled": label("sampled", f"first {len(rows)} rows of the papers config")},
            "note": "No paper in the sample matched. Raise sample, or drop the filter.",
        }

    def dist(key: str) -> dict:
        counts: dict[str, int] = {}
        for row in selected:
            value = row.get(key)
            if value in (None, ""):
                continue
            counts[str(value)] = counts.get(str(value), 0) + 1
        ordered = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:10]
        return {k: {"count": v, "pct": pct(v, len(selected))} for k, v in ordered}

    package_counts: dict[str, int] = {}
    for row in selected:
        for pkg in row.get("packages") or []:
            package_counts[str(pkg)] = package_counts.get(str(pkg), 0) + 1
    top_packages = sorted(package_counts.items(), key=lambda kv: kv[1], reverse=True)[:15]

    def numeric(key: str):
        return median([r.get(key) for r in selected if isinstance(r.get(key), (int, float))])

    def share(key: str):
        vals = [1 if r.get(key) else 0 for r in selected if key in r]
        return pct(sum(vals), len(vals)) if vals else None

    return {
        "filters": {"package": package, "document_class": document_class, "query": query},
        "papers_matched": len(selected),
        "sampled": len(rows),
        "document_class": dist("document_class"),
        "bibliography_system": dist("bibliography_system"),
        "top_packages": [{"package": p, "papers": c, "pct": pct(c, len(selected))} for p, c in top_packages],
        "package_usage_pct": {
            key: share(key)
            for key in (
                "uses_amsmath",
                "uses_tikz",
                "uses_hyperref",
                "uses_cleveref",
                "uses_siunitx",
                "uses_booktabs",
                "uses_algorithm2e",
                "uses_natbib",
                "uses_subcaption",
            )
        },
        "medians": {
            "n_cite": numeric("n_cite"),
            "n_ref": numeric("n_ref"),
            "n_table_env": numeric("n_table_env"),
            "n_tabular": numeric("n_tabular"),
            "n_figure_env": numeric("n_figure_env"),
            "n_equation_env": numeric("n_equation_env"),
            "n_inline_math": numeric("n_inline_math"),
            "n_newcommand": numeric("n_newcommand"),
            "median_line_chars": numeric("median_line_chars"),
            "total_tex_lines": numeric("total_tex_lines"),
        },
        "hygiene": {
            "papers_with_deprecated_commands": sum(1 for r in selected if (r.get("n_deprecated_commands") or 0) > 0),
            "papers_with_todo_markers": sum(1 for r in selected if (r.get("n_todo_markers") or 0) > 0),
            "papers_with_utf8": sum(1 for r in selected if r.get("has_utf8")),
            "papers_with_bbl": sum(1 for r in selected if r.get("has_bbl_file")),
            "papers_over_120_char_lines": sum(1 for r in selected if (r.get("n_long_lines_120") or 0) > 0),
        },
        "labels": {
            "sampled": label("sampled", f"first {len(rows)} rows of BibbyResearch/arxiv-latex-anatomy, papers config"),
            "medians": label("sampled", "median over the papers that matched the filter"),
        },
        "caveats": [
            "Rows are read from the start of the split, so this describes arXiv papers in that order, not a random draw.",
            "arxiv-latex-anatomy is public: this tool needs no token.",
        ],
    }


def dataset_catalog(args: dict) -> dict:
    query = _clean(args.get("query") or "").lower()
    with open(os.path.join(DATA_DIR, "datasets.json"), encoding="utf-8") as fh:
        catalog = json.load(fh)
    items = catalog["datasets"]
    if query:
        items = [
            d
            for d in items
            if query in d["id"].lower() or query in d.get("title", "").lower() or query in " ".join(d.get("tags", [])).lower()
        ]
    return {
        "count": len(items),
        "datasets": items,
        "labels": {"datasets": label("catalog", "quoted from the Hugging Face dataset cards and repo metadata")},
        "caveats": [
            "Gated datasets need HF_TOKEN whose account has accepted the terms.",
            "These are research corpora published by BibbyResearch, not a live index of the literature.",
        ],
    }


# --------------------------------------------------------------------------- #
# LaTeX output and errors
# --------------------------------------------------------------------------- #

def _escape(value: str) -> str:
    out = str(value)
    for src, dst in (
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    ):
        out = out.replace(src, dst)
    return out


def _as_rows(value) -> list[list[str]]:
    if isinstance(value, list):
        rows = []
        for row in value:
            if isinstance(row, (list, tuple)):
                rows.append([str(c) for c in row])
            else:
                rows.append([str(row)])
        return rows
    text = str(value or "").strip("\n")
    if not text:
        return []
    sep = "\t" if "\t" in text.splitlines()[0] else ","
    return [[c.strip().strip('"') for c in line.split(sep)] for line in text.splitlines() if line.strip()]


def table_to_latex(args: dict) -> dict:
    rows = _as_rows(args.get("rows"))
    if not rows:
        raise ToolError("Give rows as a list of lists, or CSV/TSV text.")
    header = bool(args.get("header", True))
    caption = str(args.get("caption") or "")
    table_label = str(args.get("label") or "")
    booktabs = bool(args.get("booktabs", True))
    do_escape = bool(args.get("escape", True))
    placement = str(args.get("placement") or "htbp")
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    body = rows[1:] if header and len(rows) > 1 else rows

    alignment = args.get("alignment")
    if not alignment or alignment == "auto":
        letters = []
        for col in range(width):
            values = [r[col] for r in body if r[col].strip()]
            numeric = values and all(re.match(r"^[-+]?[\d,.]+\s*(%|\\%|ms|s|x)?$", v.strip()) for v in values)
            letters.append("r" if numeric else "l")
        alignment = "".join(letters)

    def cell(value: str) -> str:
        return _escape(value) if do_escape else value

    lines = []
    lines.append(r"\begin{table}[" + placement + "]")
    lines.append(r"\centering")
    if caption:
        lines.append(r"\caption{" + (_escape(caption) if do_escape else caption) + "}")
    if table_label:
        lines.append(r"\label{tab:" + re.sub(r"[^A-Za-z0-9:_-]", "", table_label) + "}")
    lines.append(r"\begin{tabular}{" + alignment + "}")
    if booktabs:
        lines.append(r"\toprule")
    if header and len(rows) > 1:
        lines.append(" & ".join(cell(c) for c in rows[0]) + r" \\")
        lines.append(r"\midrule" if booktabs else r"\hline")
    for row in body:
        lines.append(" & ".join(cell(c) for c in row) + r" \\")
    if booktabs:
        lines.append(r"\bottomrule")
    else:
        lines.append(r"\hline")
    lines.append(r"\end{tabular}")
    lines.append(r"\end{table}")
    latex = "\n".join(lines)
    return {
        "latex": latex,
        "columns": width,
        "body_rows": len(body),
        "alignment": alignment,
        "labels": {"latex": label("computed", "built from the rows you supplied; no model text inside the table")},
        "caveats": [
            "Requires booktabs when booktabs is true: \\usepackage{booktabs}.",
            "Escaping is on by default; turn it off if your cells already contain LaTeX.",
        ],
    }


def _load_error_rules() -> list[dict]:
    with open(os.path.join(DATA_DIR, "latex_errors.json"), encoding="utf-8") as fh:
        return json.load(fh)["rules"]


def explain_latex_error(args: dict) -> dict:
    text = str(args.get("log") or args.get("message") or "")
    if not text.strip():
        raise ToolError("Paste the LaTeX log or the error line.")
    rules = _load_error_rules()
    lower = text.lower()
    hits = []
    for rule in rules:
        for pattern in rule["match"]:
            if pattern.lower() in lower:
                line = None
                m = re.search(r"l\.(\d+)", text)
                if m:
                    line = int(m.group(1))
                hits.append(
                    {
                        "error": rule["title"],
                        "cause": rule["cause"],
                        "fix": rule["fix"],
                        "line": line,
                        "doc": rule.get("doc"),
                    }
                )
                break
    if not hits:
        first = next((ln.strip() for ln in text.splitlines() if ln.strip().startswith("!")), "")
        return {
            "matched": False,
            "first_error_line": first,
            "note": "No known pattern matched. The first line starting with '!' is the error; the line above it in the log is usually the cause.",
            "labels": {"rules": label("catalog", "curated rule set bundled with this server")},
        }
    return {
        "matched": True,
        "diagnoses": hits[:5],
        "labels": {"rules": label("catalog", "curated rule set bundled with this server, matched against your log")},
        "caveats": ["A log can contain several independent errors; fix the first one and recompile."],
    }


# --------------------------------------------------------------------------- #
# deterministic LaTeX work
# --------------------------------------------------------------------------- #

def compile_latex(args: dict) -> dict:
    from . import latex

    result = latex.compile_tex(
        str(args.get("source") or ""),
        files=args.get("files"),
        engine=str(args.get("engine") or "pdflatex"),
        timeout=int(args.get("timeout") or 45),
    )
    if result["errors"]:
        rules = _load_error_rules()
        first = result["errors"][0]["message"].lower()
        for rule in rules:
            if any(pattern.lower() in first for pattern in rule["match"]):
                result["diagnosis"] = {"error": rule["title"], "cause": rule["cause"], "fix": rule["fix"]}
                break
    return result


def lint_latex(args: dict) -> dict:
    from . import latex

    return latex.lint_tex(str(args.get("source") or ""), bibtex=args.get("bibtex"))


def document_stats(args: dict) -> dict:
    from . import latex

    return latex.document_stats(
        str(args.get("source") or ""),
        limits=args.get("limits"),
        words_per_page=int(args.get("words_per_page") or 550),
    )


# --------------------------------------------------------------------------- #
# reference verification
# --------------------------------------------------------------------------- #

def _arxiv_record(arxiv_id: str) -> dict:
    xml = get_text(
        "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"id_list": arxiv_id}),
        "application/atom+xml",
    )
    root = ET.fromstring(xml)
    entry = root.find("a:entry", ATOM)
    if entry is None:
        raise ToolError(f"arXiv has no record for {arxiv_id}.")
    authors = [_clean(a.findtext("a:name", default="", namespaces=ATOM)) for a in entry.findall("a:author", ATOM)]
    published = _clean(entry.findtext("a:published", default="", namespaces=ATOM))
    pc = entry.find("arxiv:primary_category", ATOM)
    return {
        "source": "arxiv",
        "title": _clean(entry.findtext("a:title", default="", namespaces=ATOM)),
        "authors": authors,
        "year": int(published[:4]) if published[:4].isdigit() else None,
        "venue": _clean(entry.findtext("arxiv:journal_ref", default="", namespaces=ATOM)) or "arXiv",
        "doi": _clean(entry.findtext("arxiv:doi", default="", namespaces=ATOM)),
        "arxiv_id": arxiv_id,
        "primary_class": pc.get("term", "") if pc is not None else "",
    }


def _crossref_record(doi: str) -> dict:
    data = get_json("https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="") + f"?mailto={q(CROSSREF_MAILTO)}")
    msg = (data or {}).get("message", {})
    authors = []
    for a in msg.get("author") or []:
        name = " ".join(x for x in [a.get("given", ""), a.get("family", "")] if x).strip()
        if name:
            authors.append(name)
    return {
        "source": "crossref",
        "title": _clean(_first(msg.get("title"))),
        "authors": authors,
        "year": _year_from_crossref(msg),
        "venue": _clean(_first(msg.get("container-title"))),
        "publisher": _clean(msg.get("publisher")),
        "volume": _clean(msg.get("volume")),
        "issue": _clean(msg.get("issue")),
        "pages": _clean(msg.get("page")),
        "type": msg.get("type"),
        "doi": msg.get("DOI") or doi,
        "url": f"https://doi.org/{msg.get('DOI') or doi}",
    }


def _containment(small: str, big: str) -> float:
    """Share of the smaller title's tokens that appear in the larger text."""
    x = set(norm_title(small).split())
    y = set(norm_title(big).split())
    if not x or not y:
        return 0.0
    return round(len(x & y) / len(x), 2)


def _overlap(a: str, b: str) -> float:
    x = set(norm_title(a).split())
    y = set(norm_title(b).split())
    if not x or not y:
        return 0.0
    return round(len(x & y) / len(x | y), 2)


def verify_reference(args: dict) -> dict:
    raw = _clean(args.get("doi") or args.get("identifier") or "")
    doi = DOI_RE.search(raw)
    entry = None
    authoritative = None
    if not doi and args.get("entry"):
        parsed = _parse_bib(str(args.get("entry")))
        if not parsed:
            raise ToolError("That does not parse as a BibTeX entry.")
        entry = parsed[0]
        fields = entry["fields"]
        doi = DOI_RE.search(fields.get("doi", ""))
        arxiv = re.search(r"(\d{4}\.\d{4,5})", fields.get("eprint", "") + " " + fields.get("arxiv_id", ""))
        if doi:
            authoritative = _crossref_record(doi.group(0))
        elif arxiv:
            authoritative = _arxiv_record(arxiv.group(1))
        else:
            raise ToolError("Give a DOI, an arXiv id, or a BibTeX entry that carries one.")
    elif doi:
        authoritative = _crossref_record(doi.group(0))
    else:
        raise ToolError("Give a DOI, an arXiv id, or a BibTeX entry.")

    result = {
        "authoritative": authoritative,
        "labels": {
            "authoritative": label(
                "live", "the publisher's or arXiv's own record, fetched now; this is the value to trust"
            )
        },
    }
    if entry:
        fields = entry["fields"]
        differences = []
        if fields.get("title") and authoritative.get("title"):
            if _containment(authoritative["title"], fields["title"]) < 0.8:
                differences.append(
                    {
                        "field": "title",
                        "severity": "serious",
                        "yours": fields["title"],
                        "source": authoritative["title"],
                    }
                )
        mine = fields.get("year", "")
        theirs = str(authoritative.get("year") or "")
        if mine and theirs and mine[:4] != theirs[:4]:
            differences.append({"field": "year", "yours": mine, "source": theirs})
        for key in ("journal", "booktitle"):
            if fields.get(key) and authoritative.get("venue"):
                mine_venue, theirs_venue = fields[key], authoritative["venue"]
                if _overlap(mine_venue, theirs_venue) < 0.5 and not (
                    norm_title(mine_venue) and norm_title(mine_venue) in norm_title(theirs_venue)
                ):
                    differences.append(
                        {
                            "field": "venue",
                            "severity": "note",
                            "yours": mine_venue,
                            "source": theirs_venue,
                            "message": "venue wording differs; abbreviations usually differ from the deposited title",
                        }
                    )
        mine_authors = [a.strip() for a in re.split(r"\s+and\s+", fields.get("author", "")) if a.strip()]
        if mine_authors and authoritative.get("authors"):
            if len(mine_authors) != len(authoritative["authors"]):
                differences.append(
                    {
                        "field": "author count",
                        "severity": "serious",
                        "yours": str(len(mine_authors)),
                        "source": str(len(authoritative["authors"])),
                    }
                )
            else:
                last_mine = mine_authors[-1].split(",")[0].strip().lower()
                last_theirs = authoritative["authors"][-1].split()[-1].strip().lower()
                if last_mine and last_theirs and last_mine not in last_theirs and last_theirs not in last_mine:
                    differences.append(
                        {
                            "field": "last author",
                            "severity": "serious",
                            "yours": mine_authors[-1],
                            "source": authoritative["authors"][-1],
                        }
                    )
        result["entry_key"] = entry["key"]
        serious = [d for d in differences if d.get("severity") == "serious"]
        result["differences"] = differences
        result["verdict"] = (
            "matches the source record"
            if not differences
            else "differs in a field that matters" if serious else "matches, with wording differences only"
        )
        result["caveats"] = [
            "A difference is not automatically your error: Crossref records are sometimes incomplete.",
            "The source record is what a reader who follows the DOI will see.",
        ]
    return result


def resolve_reference_string(args: dict) -> dict:
    reference = _clean(args.get("reference"))
    if len(reference) < 15:
        raise ToolError("Paste the full reference string, as it appears in a bibliography.")
    limit = int(args.get("limit") or 3)
    candidates: list[dict] = []
    notes: list[str] = []

    # 1. Bibby's own corpus: real reference strings paired with the DOI they resolve to.
    try:
        found = hf.search("BibbyResearch/refpairs-1m", reference, limit)
        for row in found["rows"]:
            pair = map_refpair_row(row)
            if pair["doi"]:
                candidates.append(
                    {
                        "source": "refpairs-1m",
                        "doi": pair["doi"],
                        "title": pair["title"],
                        "year": pair["year"],
                        "venue": pair["container"],
                        "reference_string": pair["reference_string"],
                        "asserted_by": pair["asserted_by"],
                        "similarity": _containment(pair["reference_string"] or reference, reference),
                    }
                )
    except ToolError as exc:
        notes.append(str(exc))

    # 2. Crossref bibliographic match, scored against the string you pasted.
    try:
        params = {"query.bibliographic": reference, "rows": 5, "mailto": CROSSREF_MAILTO}
        data = get_json("https://api.crossref.org/works?" + urllib.parse.urlencode(params))
        for item in (data.get("message") or {}).get("items", []):
            title = _clean(_first(item.get("title")))
            if not title:
                continue
            candidates.append(
                {
                    "source": "crossref",
                    "doi": item.get("DOI"),
                    "title": title,
                    "year": _year_from_crossref(item),
                    "venue": _clean(_first(item.get("container-title"))),
                    "similarity": _overlap(reference, title),
                }
            )
    except ToolError as exc:
        notes.append(f"crossref: {exc}")

    if not candidates:
        raise ToolError("No candidate record found. Nothing here should be cited until a DOI is supplied.")

    years = set(re.findall(r"\b(19|20)\d{2}\b", reference))
    for cand in candidates:
        title = cand.get("title") or " ".join(str(v) for v in (cand.get("row") or {}).values() if isinstance(v, str))
        score = _containment(title, reference) if title else 0.0
        if cand.get("year") and str(cand["year"]) in years:
            score = min(1.0, score + 0.1)
        cand["similarity"] = round(score, 2)
    title_counts: dict[str, int] = {}
    for cand in candidates:
        key = norm_title(cand.get("title") or "")
        if key:
            title_counts[key] = title_counts.get(key, 0) + 1
    seen_titles = set()
    unique = []
    for cand in sorted(candidates, key=lambda c: c.get("similarity") or 0, reverse=True):
        key = norm_title(cand.get("title") or "")
        if key and key in seen_titles:
            continue
        seen_titles.add(key)
        unique.append(cand)
    candidates = unique
    best = candidates[0]
    score = best.get("similarity") or 0
    confidence = "high" if score >= 0.75 else "medium" if score >= 0.5 else "low"

    duplicate_count = title_counts.get(norm_title(best.get("title") or ""), 1)
    ambiguous = duplicate_count > 1
    if ambiguous and confidence == "high":
        confidence = "medium"
    out = {
        "resolved": best if confidence != "low" else None,
        "confidence": confidence,
        "candidates": candidates[:limit],
        "labels": {
            "candidates": label("live", "Crossref bibliographic search plus Bibby's refpairs corpus where a token is set"),
            "confidence": label("computed", "token overlap between your string and the candidate title"),
        },
        "caveats": [
            "Confidence is a string-overlap heuristic. Open the DOI before citing it.",
            "Low confidence means no record matched well enough to cite.",
        ]
        + (
            [
                f"{duplicate_count} different DOI registrations share this title; pick the one from the publisher "
                "of record rather than the first result."
            ]
            if ambiguous
            else []
        ),
    }
    if notes:
        out["notes"] = notes
    return out


# --------------------------------------------------------------------------- #
# figures and paper review
# --------------------------------------------------------------------------- #

def render_diagram(args: dict) -> dict:
    from . import diagrams

    spec = args.get("spec")
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except ValueError:
            raise ToolError("spec must be an object, or JSON text of one.") from None
    return diagrams.render(spec or {})


def paper_review(args: dict) -> dict:
    from . import latex

    source = str(args.get("source") or "")
    if not source.strip():
        raise ToolError("Give the LaTeX source of the paper to review.")
    bibtex = args.get("bibtex")
    limits = args.get("limits") or None
    venue = _clean(args.get("venue") or "")

    compile_result = None
    try:
        compile_result = latex.compile_tex(source, files=args.get("files"), timeout=int(args.get("timeout") or 45))
    except ToolError as exc:
        compile_note = str(exc)
    else:
        compile_note = ""
    lint_result = latex.lint_tex(source, bibtex=bibtex)
    stats_result = latex.document_stats(source, limits=limits)

    blocking = []
    if compile_result and not compile_result.get("succeeded"):
        for err in compile_result.get("errors", [])[:5]:
            where = f"{err['file']}:{err['line']}" if err.get("line") else "source"
            blocking.append(f"{where}: {err['message']}")
        if compile_result.get("diagnosis"):
            blocking.append(f"diagnosis: {compile_result['diagnosis']['cause']} Fix: {compile_result['diagnosis']['fix']}")
    elif compile_note:
        blocking.append(f"not compiled: {compile_note}")

    errors = [i for i in lint_result["issues"] if i["severity"] == "error"]
    warnings = [i for i in lint_result["issues"] if i["severity"] == "warning"]

    venue_specs = None
    if venue:
        try:
            venue_specs = venue_requirements({"venue": venue, "limit": 3})
        except ToolError as exc:
            venue_specs = {"error": str(exc)}

    reviewer_voice = None
    try:
        found = hf.search("BibbyResearch/plos-peer-review", " ".join((venue or "manuscript", "method", "clarity")), 3)
        reviewer_voice = [
            {
                "excerpt": _txt(r.get("text"), 700),
                "decision": r.get("decision") or "",
                "words": int(_num(r.get("n_words")) or 0) or None,
                "kind": r.get("kind") or "",
            }
            for r in found["rows"]
            if _clean(r.get("text"))
        ]
    except ToolError:
        reviewer_voice = None

    stats = stats_result["stats"]
    verdict = "not submittable yet" if blocking else ("submittable after the warnings are fixed" if errors else "structurally clean")

    report = {
        "verdict": verdict,
        "compiles": bool(compile_result and compile_result.get("succeeded")),
        "pages": (compile_result or {}).get("pages"),
        "blocking": blocking,
        "errors": [f"line {i['line']}: {i['message']}" if i.get("line") else i["message"] for i in errors][:12],
        "warnings": [f"line {i['line']}: {i['message']}" if i.get("line") else i["message"] for i in warnings][:15],
        "counts": stats,
        "limit_checks": stats_result.get("limit_checks"),
        "within_limits": stats_result.get("within_limits"),
        "venue_specs": venue_specs,
        "reviewer_voice": reviewer_voice,
        "labels": {
            "compiles": label("computed", "the real compiler ran on this source"),
            "counts": label("computed", "counted from the source"),
            "pages": label("computed", "read from the produced PDF"),
            "reviewer_voice": label("live", "PLOS reviewer reports from Bibby's corpus, when a token is set"),
        },
        "caveats": [
            "This is a structural review: compilation, structure, counts and citation wiring. It cannot judge whether the science is right.",
            "Only text files can be compiled here, so a paper that needs figures or a custom class may need the files supplied.",
        ],
    }
    lines = [f"Verdict: {verdict}"]
    if blocking:
        lines.append("Blocking: " + "; ".join(blocking[:4]))
    lines.append(
        f"Length: {stats['words']} words, {stats['figures']} figures, {stats['tables']} tables, "
        f"{stats['citations']} citations ({stats['unique_cite_keys']} unique keys), "
        f"about {max(0.1, stats['estimated_pages']):.1f} pages."
    )
    if stats_result.get("limit_checks"):
        for key, check in stats_result["limit_checks"].items():
            state = "ok" if check["ok"] else "over"
            lines.append(f"Limit {key}: {check['actual']} vs {check['limit']} ({state}).")
    if warnings:
        lines.append(f"Warnings: {len(warnings)}; first is {warnings[0]['message']}")
    report["markdown"] = "\n".join(lines)
    return report


# --------------------------------------------------------------------------- #
# registry
# --------------------------------------------------------------------------- #

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True}
LOCAL_ONLY = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}

TOOLS = [
    {
        "name": "search_papers",
        "title": "Search papers",
        "description": (
            "Find citable records for a topic: every result carries a DOI or an arXiv id, so it can be verified. "
            "Use it as the entry point to a review, then call get_bibtex or verify_reference on what you keep. "
            "Records without an identifier are dropped rather than shown."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to search for, in natural language."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
                "year_from": {"type": "integer", "description": "Earliest publication year."},
                "year_to": {"type": "integer", "description": "Latest publication year."},
                "sources": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["crossref", "arxiv"]},
                    "description": "Which sources to query. Default both.",
                },
            },
            "required": ["query"],
        },
        "handler": search_papers,
    },
    {
        "name": "get_bibtex",
        "title": "Get BibTeX for a DOI or arXiv id",
        "description": (
            "Resolve a DOI or arXiv id to its BibTeX entry from the registrar's own record. Use this "
            "before citing anything: it never writes an entry from memory."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string", "description": "A DOI (10.xxxx/...) or arXiv id (2401.01234)."},
            },
            "required": ["identifier"],
        },
        "handler": get_bibtex,
    },
    {
        "name": "check_bibliography",
        "title": "Check a .bib file",
        "description": (
            "Parse a BibTeX file and report duplicate keys, duplicate DOIs, missing required fields, bad "
            "years, and DOIs whose registered title does not match the entry."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "bibtex": {"type": "string", "description": "The contents of the .bib file."},
                "verify_dois": {"type": "boolean", "default": True, "description": "Resolve DOIs against Crossref."},
            },
            "required": ["bibtex"],
        },
        "handler": check_bibliography,
    },
    {
        "name": "citation_contexts",
        "title": "How papers cite a claim",
        "description": (
            "Search Bibby's PMC citation-context corpus for real sentences that cite work around a claim. "
            "Use it to see how a finding is cited in practice, and to find phrasing to avoid. Needs HF_TOKEN."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The claim or phrase to look for."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
            },
            "required": ["query"],
        },
        "handler": citation_contexts,
    },
    {
        "name": "related_work_examples",
        "title": "Related-work section examples",
        "description": (
            "Pull real related-work sections on a topic from arXiv, with word and citation counts, so you "
            "can match the density and shape of the field. Needs HF_TOKEN."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
            },
            "required": ["topic"],
        },
        "handler": related_work_examples,
    },
    {
        "name": "section_patterns",
        "title": "Section length and citation density",
        "description": (
            "Measure how long a named section runs and how densely it cites, from PMC paper sections. "
            "Useful for 'how long should my introduction be'. Needs HF_TOKEN."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "section": {"type": "string", "default": "introduction"},
                "limit": {"type": "integer", "minimum": 3, "maximum": 50, "default": 25},
            },
        },
        "handler": section_patterns,
    },
    {
        "name": "venue_requirements",
        "title": "Venue figure and column requirements",
        "description": (
            "Look up column widths, DPI and file rules for a journal or conference from Bibby's venue "
            "spec table. Needs HF_TOKEN."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "venue": {"type": "string", "description": "Venue or journal name."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 6},
            },
            "required": ["venue"],
        },
        "handler": venue_requirements,
    },
    {
        "name": "reference_style_report",
        "title": "Reference formatting disagreements",
        "description": (
            "See where publishers' deposited reference metadata disagrees, for a publisher, style or field. "
            "Use it to decide which reference fields to trust. Needs HF_TOKEN."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Publisher, style or field, e.g. 'Elsevier' or 'page'."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 12},
            },
            "required": ["query"],
        },
        "handler": reference_style_report,
    },
    {
        "name": "latex_anatomy",
        "title": "How papers are built in LaTeX",
        "description": (
            "Aggregate real arXiv sources: document classes, package usage, package co-usage, citation and "
            "float counts, deprecated commands. Filter by package, document class or title. Public data, no token."
        ),
        "annotations": READ_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "package": {"type": "string", "description": "Only papers using this package, e.g. 'booktabs'."},
                "document_class": {"type": "string", "description": "Only this document class, e.g. 'article'."},
                "query": {"type": "string", "description": "Substring of the paper title."},
                "sample": {"type": "integer", "minimum": 50, "maximum": 900, "default": 300},
            },
        },
        "handler": latex_anatomy,
    },
    {
        "name": "dataset_catalog",
        "title": "Bibby research corpora",
        "description": (
            "List the datasets BibbyResearch publishes on Hugging Face with what each is good for, licence, "
            "size and whether it needs a token. Use it to pick the right corpus for a question."
        ),
        "annotations": LOCAL_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Filter by name, tag or purpose."}},
        },
        "handler": dataset_catalog,
    },
    {
        "name": "table_to_latex",
        "title": "Build a LaTeX table",
        "description": (
            "Turn rows into a booktabs LaTeX table with caption, label, inferred alignment and escaping. "
            "Deterministic: the table is built from the cells you pass."
        ),
        "annotations": LOCAL_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {
                "rows": {
                    "description": "Rows as a list of lists, or CSV/TSV text. First row is the header when header is true.",
                    "anyOf": [{"type": "array", "items": {"type": "array", "items": {"type": "string"}}}, {"type": "string"}],
                },
                "header": {"type": "boolean", "default": True},
                "caption": {"type": "string"},
                "label": {"type": "string", "description": "Label without the tab: prefix."},
                "alignment": {"type": "string", "description": "'auto' or a column spec like 'lrr'."},
                "booktabs": {"type": "boolean", "default": True},
                "escape": {"type": "boolean", "default": True},
                "placement": {"type": "string", "default": "htbp"},
            },
            "required": ["rows"],
        },
        "handler": table_to_latex,
    },
    {
        "name": "explain_latex_error",
        "title": "Explain a LaTeX error",
        "description": (
            "Match a LaTeX log or error line against a curated rule set and return the cause, the fix and "
            "the line number when the log has one."
        ),
        "annotations": LOCAL_ONLY,
        "inputSchema": {
            "type": "object",
            "properties": {"log": {"type": "string", "description": "The log text or the error line."}},
            "required": ["log"],
        },
        "handler": explain_latex_error,
    },
    {
        "name": "compile_latex",
        "title": "Compile LaTeX and return the real errors",
        "description": (
            "Run pdflatex (or lualatex/xelatex) on a document and return what the compiler actually said: "
            "file and line for each error, the warning list, the real page count and a diagnosis of the first "
            "error. Use this instead of guessing why a document fails. Shell escape is disabled."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "The main .tex file contents."},
                "files": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "Extra text files by name, such as refs.bib or a local .sty.",
                },
                "engine": {"type": "string", "enum": ["pdflatex", "lualatex", "xelatex"], "default": "pdflatex"},
                "timeout": {"type": "integer", "minimum": 5, "maximum": 120, "default": 45},
            },
            "required": ["source"],
        },
        "handler": compile_latex,
    },
    {
        "name": "lint_latex",
        "title": "Static checks on a .tex file",
        "description": (
            "Check LaTeX source without compiling: unclosed or mismatched environments, unbalanced braces and "
            "math delimiters, booktabs rules without the package, unescaped ampersands, undefined \\ref targets, "
            "duplicate labels, floats without caption or label, deprecated commands, and \\cite keys missing from "
            "the .bib you supply."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "The .tex file contents."},
                "bibtex": {"type": "string", "description": "Optional .bib contents, so citations can be checked."},
            },
            "required": ["source"],
        },
        "handler": lint_latex,
    },
    {
        "name": "document_stats",
        "title": "Word, float and citation counts, against limits",
        "description": (
            "Count words, characters, figures, tables, equations, citations and unique citation keys from a .tex "
            "file, estimate pages, and check each count against limits you pass (for example a venue's word or "
            "figure cap). Counts are computed; the page figure is an estimate and says so."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "limits": {
                    "type": "object",
                    "properties": {
                        "words": {"type": "integer"},
                        "pages": {"type": "integer"},
                        "figures": {"type": "integer"},
                        "tables": {"type": "integer"},
                    },
                },
                "words_per_page": {"type": "integer", "default": 550},
            },
            "required": ["source"],
        },
        "handler": document_stats,
    },
    {
        "name": "render_diagram",
        "title": "Render a figure from a spec",
        "description": (
            "Draw a real figure and return the image plus its SVG: a flow or architecture diagram from nodes and "
            "edges, or a bar or line chart from labelled series. Use it when the user needs a figure rather than a "
            "description of one."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": {
                    "type": "object",
                    "description": (
                        "flow: {type:'flow', title, direction:'TB'|'LR', nodes:[{id,label,shape}], "
                        "edges:[{from,to,label,dashed}]}. chart: {type:'bar'|'line', title, y_label, labels:[], "
                        "series:[{name,values:[]}]}."
                    ),
                }
            },
            "required": ["spec"],
        },
        "handler": render_diagram,
    },
    {
        "name": "paper_review",
        "title": "Pre-submission review of a paper",
        "description": (
            "Compile, lint and measure a paper in one pass, then report a verdict: blocking compile errors, "
            "structural problems with line numbers, word and float counts against limits, and the reviewer-report "
            "voice from Bibby's PLOS corpus when a token is set. A structural review, not a judgement of the science."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "The main .tex contents."},
                "files": {"type": "object", "additionalProperties": {"type": "string"}},
                "bibtex": {"type": "string"},
                "venue": {"type": "string", "description": "Venue name, for its figure and column specs."},
                "limits": {
                    "type": "object",
                    "properties": {
                        "words": {"type": "integer"},
                        "pages": {"type": "integer"},
                        "figures": {"type": "integer"},
                        "tables": {"type": "integer"},
                    },
                },
            },
            "required": ["source"],
        },
        "handler": paper_review,
    },
    {
        "name": "verify_reference",
        "title": "Diff a reference against the publisher's record",
        "description": (
            "Take a DOI, arXiv id or a whole BibTeX entry and return the authoritative record plus every field that "
            "disagrees with it: title, year, venue, author count, last author. This is how a citation that looks "
            "real but is wrong gets caught."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "doi": {"type": "string"},
                "identifier": {"type": "string"},
                "entry": {"type": "string", "description": "A single BibTeX entry to check."},
            },
        },
        "handler": verify_reference,
    },
    {
        "name": "resolve_reference_string",
        "title": "Turn a reference string into a DOI",
        "description": (
            "Given a bibliography line as it appears in a paper, find the DOI it resolves to and say how confident "
            "the match is. Uses Bibby's refpairs corpus when a token is set and Crossref otherwise. Returns no "
            "resolved DOI when nothing matches well enough."
        ),
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "The full reference line."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 3},
            },
            "required": ["reference"],
        },
        "handler": resolve_reference_string,
    },
]

BY_NAME = {tool["name"]: tool for tool in TOOLS}
