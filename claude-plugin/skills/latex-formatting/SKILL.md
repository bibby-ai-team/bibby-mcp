---
name: latex-formatting
description: Produce LaTeX tables, diagnose compile errors and choose packages and venue formatting with Bibby. Use when the user asks for a LaTeX table, has a compile error or log to explain, asks which packages or document class to use, or needs a figure, column or reference format for a venue.
---

# LaTeX output that compiles

## Tables

Call `table_to_latex` with the rows the user gave you. Defaults are booktabs, escaped cells and inferred alignment. Pass `header: false` when the first row is data.

Then tell the user the one thing that will break their build if they skip it: `\usepackage{booktabs}` in the preamble. If their cell text already contains LaTeX, pass `escape: false`.

Do not hand-write a table when the tool can build it. If the tool's output needs a change, change the input and call it again.

## Errors

Call `compile_latex` with the source. It returns the compiler's own errors with file and line, the warning list, the real page count, and a diagnosis of the first error. Report the first error only, because later ones are usually fallout.

If TeX is not installed on the server, `compile_latex` says so. Then call `lint_latex` and `explain_latex_error` instead, and tell the user the document was not actually compiled.

## Package and class choices

Call `latex_anatomy` before recommending a package:

- `package: "booktabs"` tells you what papers using booktabs also load, which is a defensible default set.
- `document_class: "article"` gives the class distribution and median float and citation counts for that class.
- No filter gives the overall picture: document classes, bibliography systems, median tables, figures and citations.

Always say the sample size and that rows come from the start of the dataset, not a random draw.

## Before handing anything over

Run `lint_latex` on the file with its `.bib`, then `document_stats` with the venue's limits if the user has them. Fix what the lint reports, and quote the counts with their basis: counted, or estimated from word count.

## Venue formatting

Call `venue_requirements` with the venue name for column widths, DPI and figure rules. Call `reference_style_report` when the question is about reference fields, such as whether page ranges or article numbers are reliable for a publisher.

Add one caveat: the dataset records what was measured, and the venue's current author kit wins.

## Hard rules

- Never state a compile error's cause without the log or a tool diagnosis.
- Never present a sampled statistic as a fact about all papers.
- Never recommend a package you have not seen used in the data.
