---
name: literature-review
description: Run a literature review on a topic using Bibby's paper search and corpora, ending with a shortlist whose every reference resolves to a real record. Use when the user asks for a literature review, related work, background research, a reading list, or asks what has been published on a topic.
---

# Literature review with Bibby

You have live search over Crossref and arXiv, plus corpora of real published papers. Use them; do not write a review from memory.

## 1. Fix the question first

Write the question in one sentence before searching, and say it back to the user. If the topic is broad, split it into two or three narrower queries rather than one long one. A review that answers a vague question with five vague papers is worse than no review.

## 2. Search, then search again

Call `search_papers` once per query. Vary the wording: the technical term, the plain-English term, and the name of the method family. Set `year_from` when the user cares about recent work.

Report what came back: how many records, from which sources, and the year range. If a source failed, say which one.

## 3. Read the shape of the field, not just the titles

- `related_work_examples` shows how published related-work sections on this topic are built: how long, how many citations, how densely cited.
- `citation_contexts` shows the sentences that cite work around the claim you are writing about. Use it to see whether a claim is usually stated with a hedge, attributed to one paper, or treated as settled.
- `section_patterns` gives length and citation density for a named section, if the user is drafting.

Quote the numbers you use and label them as sampled, with the sample size.

## 4. Build the shortlist, then verify every entry

For each paper you intend to keep, call `get_bibtex` with its DOI or arXiv id. If it does not resolve, drop it and say so. Never keep a reference that came only from a search snippet.

When you have the entries, run `verify_reference` on the ones that matter most. It returns the publisher's record and any field that disagrees, which is how a real paper attached to the wrong metadata gets caught.

When the shortlist is done, paste the BibTeX into `check_bibliography` once. Fix what it reports before you hand anything over.

## 5. Write the review

Structure it as: what the field agrees on, where it splits, what is missing, and what the reader should read first. Every factual claim about a paper must trace to a record you resolved. Where the corpus cannot settle something, say "the sources here do not settle this" rather than smoothing it over.

## Hard rules

- Never invent a paper, author, venue, year or DOI. If you cannot resolve it, it does not go in.
- Never present a sample as the whole literature. `search_papers` sees Crossref and arXiv only; say so when coverage matters.
- Do not cite a paper for a claim its title does not support. Open the abstract you already have, or leave the claim unsupported.
