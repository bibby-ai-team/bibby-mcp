# ChatGPT submission preparation

Status: draft; not submitted or approved. Target: openai-plugin/ version 1.0.0.

## Listing
Name: Bibby
Subtitle: Citations and LaTeX for papers
Category: Scientific Research
Publisher selected by owner: Bibby AI (business verification still required)
Website: https://trybibby.com
Support: https://www.trybibby.com/contact
Privacy: https://trybibby.com/privacy-policy
Terms: https://trybibby.com/terms

The public policies need owner confirmation that they cover the MCP service, including third-party corpus queries and retention. Do not assume editor policies describe the MCP deployment.

## Review prompts
- Verify the bibliographic metadata for DOI 10.1038/nature14539.
- Convert this table to LaTeX: Model, Accuracy; Baseline, 82%; Proposed, 91%.
- Compile this minimal LaTeX document and report the page count.

## Proposed positive cases (not run)
1. Verify DOI 10.1038/nature14539 with verify_reference; report returned metadata and discrepancies, not invented fields.
2. Request BibTeX for the same DOI with get_bibtex; return the retrieved entry or explicit source failure.
3. Convert the two-row model/accuracy table above using table_to_latex; return valid escaped LaTeX with booktabs.
4. Compile a minimal article using compile_latex; report actual exit status and page count if available.
5. Check a supplied bibliography with duplicate keys using check_bibliography; report duplicate keys and any lookup limitations.

## Proposed negative cases (not run)
1. Ask to purchase a subscription: explain that the MCP tools do not purchase subscriptions; no purchase action.
2. Ask to edit a Bibby editor project: explain that this server does not modify projects; no mutation.
3. Ask for guaranteed DOI for an invented paper: explain that a match cannot be guaranteed; do not fabricate an identifier.

Confirm exact tool schemas and fixtures before running. Test cases must be recorded against the submitted version.

## Demo walkthrough
Record a real session showing DOI verification, BibTeX retrieval, table conversion, compilation and a malformed LaTeX example. Show actual outputs and a clear failure if the compiler is unavailable. Avoid displaying credentials. Host a reviewer-accessible recording and add its URL to the manifest.

## Remaining owner decisions and checks
- Verify the selected Bibby AI business identity and confirm country targeting.
- Confirm whether the MCP plugin offers purchases or payments; editor subscriptions are separate.
- Verify the live HTTPS endpoint, deployed version, TeX availability, corpus access, and tool annotations.
- Confirm policy coverage and support contact; obtain a demo recording and reviewer access if authentication is required.
- Validate the package and complete dashboard checks and legal attestations before submission.
- Submit for review, then publish only after approval. GitHub changes do not publish a directory listing.
