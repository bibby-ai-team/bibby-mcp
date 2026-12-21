---
name: citations
description: Add, check or fix references and BibTeX with Bibby, so every citation comes from a real record. Use when the user asks to cite something, build a bibliography, fix a .bib file, add references to a paper, or asks whether a citation is real.
---

# Citations that resolve

Every reference Bibby adds comes from a record at the registrar, never from the model. That is the whole point of this skill.

## Adding a reference

1. If the user gives a DOI, an arXiv id, a URL or a paper title, resolve it before writing anything.
   - DOI or arXiv id: call `get_bibtex` directly.
   - A bibliography line pasted from another paper: call `resolve_reference_string`. If confidence is low, there is no reference to add; ask for the DOI.
   - Title only: call `search_papers` with the exact title, take the record whose title matches, then call `get_bibtex` on its DOI or arXiv id.
2. If the user already has a BibTeX entry they are unsure about, call `verify_reference` with the entry. It returns the publisher's own record and every field that disagrees.
2. If nothing resolves, tell the user plainly and ask for the DOI or the PDF. Do not compose an entry that looks plausible.
3. Insert the returned BibTeX as-is. If the venue needs a specific style, change the style file, not the fields.

## Checking a bibliography

Call `check_bibliography` with the whole `.bib` text. Read the result in this order:

1. `errors` first: duplicate keys, duplicate DOIs, missing required fields. These break the build or silently drop a reference.
2. Then `doi_verification` entries with `status: "check"`: the local title and the DOI's registered title disagree. Usually a wrong DOI on a real paper. Ask which record is right.
3. Then warnings: missing year, malformed URL. Fix them quietly.

Report what you fixed and what needs the user's decision, with the citation key each item belongs to.

## What to say when something is wrong

Name the key, the field and the DOI. Example: "`smith2021` has the DOI of a different paper; the registered title is 'X', yours says 'Y'." Do not say "some references may be incorrect".

## Hard rules

- Never invent, guess or "repair" a DOI.
- A `resolve_reference_string` result of medium confidence is not a citation yet: say which registrations share the title and ask which one the user means.
- Never rewrite an author list to match a style by hand; use the style file.
- A DOI that resolves proves the record exists. It does not prove the paper supports the sentence citing it. If the user wants that checked, ask them to point at the sentence and the paper.
