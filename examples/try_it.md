# Five prompts to try once the server is connected

1. `Review the literature on table-to-LaTeX generation and give me a shortlist I can cite.`
2. `Check examples/sample.bib and tell me which references are broken.`
3. `Build a booktabs table from these numbers: Ours 91.2 F1 0.887; Baseline 88.4 F1 0.861.`
4. `Here is my LaTeX log: ! Undefined control sequence. l.42 \includegraphics{fig1} - what is wrong?`
5. `How many tables and citations do real arXiv papers in article class have? Use the sample and tell me the sample size.`

The sample bibliography deliberately contains a duplicate DOI on a different paper and an entry with no year, so `check_bibliography` has something to find.
