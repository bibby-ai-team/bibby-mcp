---
name: data-exploration
description: Explore what real papers do with writing, citations, tables, figures and LaTeX packages using Bibby's research corpora. Use when the user asks how papers in a field are written, how long sections run, how often a package or table style appears, or wants evidence behind a writing or formatting recommendation.
---

# Exploring the corpora

Bibby publishes research-writing corpora on Hugging Face. `dataset_catalog` lists them with what each is good for, its licence, its size and whether it needs a token.

## Pick the right corpus

| Question | Tool |
| --- | --- |
| What does the literature say about X? | `search_papers` |
| How do papers cite a claim like X? | `citation_contexts` |
| How is a related-work section on X built? | `related_work_examples` |
| How long is an introduction, how densely cited? | `section_patterns` |
| What packages do papers use, and with what? | `latex_anatomy` |
| What are the figure rules for a venue? | `venue_requirements` |
| Where do publishers' reference fields disagree? | `reference_style_report` |

## Report numbers honestly

Every tool returns a `labels` block saying whether a number is live, sampled or catalog. Keep that word when you report it. "In the 300 arXiv papers sampled" is honest; "most papers" is not.

If a corpus tool reports that it needs `HF_TOKEN`, say exactly that: the dataset is gated, a read token with accepted terms unlocks it, and nothing else in the plugin is affected. Do not fall back to invented statistics.

## What the corpora cannot tell you

- They describe papers that were published, not what reviewers wanted.
- They are samples from the start of a split unless the tool says otherwise.
- They cover arXiv and PMC, so fields with different publishing cultures are under-represented.

State the limit in one line when it changes the answer, and leave it out when it does not.

## Hard rules

- Never quote a number the tool did not return.
- Never merge a corpus statistic with a live search result without saying which is which.
- If two corpora disagree, say so and give both, rather than picking the tidier one.
