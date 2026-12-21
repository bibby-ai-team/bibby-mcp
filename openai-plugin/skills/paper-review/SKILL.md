---
name: paper-review
description: Review a paper before submission by compiling it, linting it and measuring it against the venue's limits. Use when the user asks for a review of their paper, a pre-submission check, a readiness check, or asks why their manuscript will not compile.
---

# Review that runs the code

A review built on reading the source misses what the compiler and the counts catch. Run them.

## 1. One pass, three checks

Call `paper_review` with the main `.tex`, the `.bib` in `files`, the `venue` if known, and `limits` when the venue has real caps.

It returns a verdict, blocking compile errors with file and line, structural errors and warnings, counts, limit checks, and (when a token is set) excerpts of real reviewer reports from Bibby's PLOS corpus.

## 2. Report in the order that matters

1. **Blocking.** It does not compile, or it compiles into something the venue rejects. Quote the compiler's own words with the line.
2. **Structural.** Undefined references, citations missing from the `.bib`, floats without labels, mismatched environments. Each with its line.
3. **Limits.** Word count, figures, tables, pages against the numbers the user gave. Say which basis each number uses: counted, or estimated from word count.
4. **Everything else.** Style notes last, and briefly.

## 3. Be precise about what this cannot do

This is a structural review. It cannot judge whether the science is right, whether the claims are supported, or whether the contribution is novel. Say that once, plainly, and do not pad the review with praise or generic advice to compensate.

If the user wants a scientific review, offer to go through the claims one at a time with `citation_contexts` and `verify_reference`, and be clear that this checks support, not truth.

## Hard rules

- Never report a compile error you did not get from the compiler.
- Never state a page count that was estimated as if it were measured; `compile_latex` gives the real one.
- Never say a paper is ready. Say what still fails.
- If the source is truncated or the figures are missing, say the review is partial and which part is missing.
