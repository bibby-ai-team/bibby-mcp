# Bibby MCP

An MCP server that adds to Claude and ChatGPT the things they cannot do by reasoning: compile LaTeX and read the real error, verify a reference against the publisher's own record, count a manuscript against a venue's limits, draw an actual figure, and answer writing questions from corpora of real published papers.

Every tool is read-only. Nothing spends money, spends Bibby AI credits, or touches a Bibby project. Python 3.8+, standard library only. Pillow is optional and only adds PNG output for figures.

```
python3 server.py            # stdio: Claude Desktop, Claude Code, Codex, any MCP client
python3 server.py --http     # HTTP on http://127.0.0.1:8765/mcp
```

## What each tool adds that the model does not have

| Tool | Returns | What the model cannot do alone | Token |
| --- | --- | --- | --- |
| `compile_latex` | Real exit status, errors with file and line, warnings, page count, diagnosis | It cannot run TeX. Without this it guesses at why a document fails. | no |
| `lint_latex` | Structural findings with line numbers | It cannot reliably balance environments, refs, labels and cite keys across a whole file | no |
| `document_stats` | Words, floats, equations, citations, unique keys, page estimate, limit checks | It cannot count exactly, and it cannot know a venue's cap | no |
| `render_diagram` | A rendered image (PNG and SVG) of a flow diagram or chart | It can describe a figure; it cannot produce the file | no |
| `paper_review` | Verdict, blocking errors, counts, limit checks, reviewer-report excerpts | It cannot compile, count, or quote real reviewer language | partly |
| `verify_reference` | The publisher's record plus every field that disagrees | It cannot check its own citation against the source of truth | no |
| `resolve_reference_string` | A DOI for a pasted bibliography line, with confidence | It guesses DOIs, which is the classic failure | partly |
| `get_bibtex` | BibTeX from Crossref or arXiv for a DOI or arXiv id | It writes plausible BibTeX instead of fetching the real entry | no |
| `check_bibliography` | Duplicate keys and DOIs, missing fields, bad years, title mismatches | It cannot diff a .bib against 25 source records in one pass | no |
| `search_papers` | Only records that carry a DOI or arXiv id | Web search returns pages; this returns citable identifiers | no |
| `citation_contexts` | Real sentences that cite work around a claim | It has never seen how PMC papers phrase this | yes |
| `related_work_examples` | Real related-work sections with word and citation counts | It cannot measure the field's own density | yes |
| `section_patterns` | Length and citation density for a named section | Same, at section level | yes |
| `venue_requirements` | Column widths, DPI, figure rules per venue | It cannot know a venue's current figure rules | yes |
| `reference_style_report` | Where publishers' reference fields disagree | It cannot know which fields are unreliable for a publisher | yes |
| `latex_anatomy` | Document classes, package usage and co-usage, float and citation medians | It cannot measure what real arXiv papers do | no |
| `dataset_catalog` | The BibbyResearch corpora, what each is for, licence, size | It cannot see which data exists | no |
| `table_to_latex` | A booktabs table with caption, label, inferred alignment, escaping | Hand-written tables break on escaping and alignment | no |
| `explain_latex_error` | Cause and fix for a log line, with the line number | Only used when no TeX is installed; `compile_latex` is better | no |

Every response carries a `labels` block saying whether a number is `live`, `sampled`, `computed` or `catalog`, and `caveats` where the answer has a limit. That is what lets a model quote a number without overstating it.

## The four areas, and which tools serve them

- **Literature review.** `search_papers` → `related_work_examples` → `citation_contexts` → `get_bibtex` / `verify_reference` → `check_bibliography`. Skill: `literature-review`.
- **Citations.** `resolve_reference_string`, `get_bibtex`, `verify_reference`, `check_bibliography`, `reference_style_report`. Skill: `citations`.
- **Paper review.** `paper_review`, which runs `compile_latex`, `lint_latex` and `document_stats` and adds the reviewer-report voice. Skill: `paper-review`.
- **Academic diagrams.** `render_diagram` returns the figure, not a description. Skill: `academic-diagrams`.
- **LaTeX output.** `table_to_latex`, `compile_latex`, `lint_latex`, `document_stats`, `latex_anatomy`, `venue_requirements`. Skill: `latex-formatting`.

## Run it locally

```bash
cd bibby-mcp
python3 tests/smoke_test.py             # offline
python3 tests/smoke_test.py --network   # adds Crossref, arXiv, Hugging Face
```

### Claude Desktop

Settings → Developer → Edit Config:

```json
{
  "mcpServers": {
    "bibby": {"command": "python3", "args": ["/absolute/path/to/bibby-mcp/server.py"]}
  }
}
```

Restart Claude Desktop; the tools appear in a conversation's tools menu.

### Claude Code

```bash
claude mcp add bibby -- python3 /absolute/path/to/bibby-mcp/server.py
```

### Other clients

`python3 server.py` speaks newline-delimited JSON-RPC 2.0 over stdin/stdout: `initialize`, `tools/list`, `tools/call`.

### HTTP and Docker

```bash
python3 server.py --http --host 0.0.0.0 --port 8765
curl -s localhost:8765/health
curl -s -X POST localhost:8765/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
docker build -t bibby-mcp . && docker run -p 8765:8765 -e HF_TOKEN=... bibby-mcp
```

Put it behind HTTPS at a stable host such as `mcp.trybibby.com/mcp`. Both directories require a public HTTPS endpoint; neither accepts a local server for a public listing.

## Requirements

| | |
| --- | --- |
| Python | 3.8+, no packages needed |
| TeX | A TeX Live install for `compile_latex`, `paper_review` and `compile` inside tests. `texlive-latex-base` covers the core; `texlive-latex-extra` and `texlive-fonts-recommended` cover the packages real papers use (booktabs, xcolor, caption). Without TeX those tools say so and the rest keep working. |
| Pillow | Optional, `pip install pillow`, adds PNG figures; without it `render_diagram` returns SVG |
| `pdfinfo` | Optional (poppler-utils), used for the real page count |

| Variable | Purpose |
| --- | --- |
| `HF_TOKEN` | Read token for the gated BibbyResearch corpora. No token is bundled, logged or written to disk. |
| `CROSSREF_MAILTO` | Contact address for Crossref's polite pool (defaults to `research@trybibby.com`) |

Most BibbyResearch datasets are gated on Hugging Face, so a token is needed for the corpus tools even though the data is public to read. Accept the terms once on each dataset page, then set the token. `arxiv-latex-anatomy` is public and needs nothing.

## What is in this folder

```
.claude-plugin/plugin.json   Claude plugin manifest
.mcp.json                    local stdio server for Claude Code and the directory
skills/                      six skills: literature review, citations, paper review, diagrams, LaTeX, data exploration
server.py                    entry point
bibby_mcp/                   tools, LaTeX compile/lint/stats, diagrams, Hugging Face client, protocol, transports
bibby_mcp/data/              dataset catalog, LaTeX error rules
assets/                      icon and logo
openai-plugin/               the ChatGPT package: plugin.json, mcp.json, skills, assets
examples/                    a sample .bib and five prompts to try
tests/smoke_test.py          offline and network checks
Dockerfile
```

The repository root **is** the Claude plugin. `openai-plugin/` is the ChatGPT ZIP, built from the same skills.

## Submit it to Claude

1. Push this repository to GitHub under Bibby's organisation. It can stay private while you validate and must be public before the listing goes live.
2. Run `claude plugin validate .` and fix what it reports.
3. <https://claude.ai/directory/manage> → **Submit new → Plugin bundle** → the repository → **Validate**.
4. Submit the MCP server as its own **MCP connector** too; a plugin that points at a server you run needs both listings. Every tool already has a `title` and `readOnlyHint`.
5. Any paid Claude plan can submit. Each new version is validated and security-scanned again.

Once hosted, point `.mcp.json` at the server:

```json
{"mcpServers": {"bibby": {"type": "http", "url": "https://mcp.trybibby.com/mcp"}}}
```

## Submit it to ChatGPT

1. Zip the contents of `openai-plugin/` so `plugin.json` sits at the ZIP root.
2. Replace the host in `openai-plugin/mcp.json` with your endpoint; it currently says `https://mcp.trybibby.com/mcp`.
3. Complete individual or business verification in the OpenAI Platform dashboard, then upload from the Plugins page.
4. Prepare five positive test cases, three negative ones, a video walkthrough, and a demo account that signs in without MFA, email codes or magic links.
5. Fill the four listing URLs in the portal: website, support, privacy policy, terms.

Skills-only plugins are not being accepted for public listing right now, so this package ships with its MCP server from the first upload. An MCP server cannot be added to an existing skills-only plugin later.

## Before you submit either one

- **Host the server.** No listing points at a local process.
- **Publish a privacy policy and terms page.** Both directories reject a submission without live URLs. From an external fetch, `trybibby.com/privacy` and `/terms` currently fall back to the homepage.
- **Create a reviewer demo account** with sample data and a password sign-in; the university-email link flow will fail OpenAI's review.
- **Decide the publishing identity.** "Bibby AI" needs business verification, a personal name needs individual verification. The verified name is what the directory shows.
- **Run the container with a real TeX install** if you want `compile_latex` in production; the base `python:3.12-slim` image has no TeX.

## Limits, stated plainly

- **TeX runs on the host.** `compile_latex` disables shell escape and restricts file reads to the working directory, but a hosted deployment should still run inside a container with no network.
- **No Bibby API is used.** Nothing here compiles through Bibby, edits a Bibby project or spends AI credits.
- **Corpora are samples.** Corpus tools read from the start of a dataset split and say so in `caveats`.
- **Coverage is Crossref, arXiv and PMC.** Fields that publish elsewhere are under-represented.
- **`resolve_reference_string` is a heuristic.** It returns no DOI when the match is weak, and warns when several registrations share a title.

## Licence

MIT. See `LICENSE`.
