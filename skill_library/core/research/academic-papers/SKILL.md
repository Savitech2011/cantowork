---
name: academic-papers
description: Find, read and summarise academic papers (arXiv, Semantic Scholar, PubMed) and write literature reviews with proper citations.
---

# Academic papers

## Find
- arXiv API (no key): `http://export.arxiv.org/api/query?search_query=all:"diffusion models"&sortBy=submittedDate&max_results=20`
- Semantic Scholar (no key for light use):
  `https://api.semanticscholar.org/graph/v1/paper/search?query=…&fields=title,year,authors,citationCount,abstract,url&limit=20`
- PubMed for medicine: `https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term=…&retmode=json`
Fetch these with `run_python` (requests/httpx) and print a compact table: year,
title, first author, citations, link.

## Choose what to read
Prefer: recent surveys for orientation, highly cited foundational papers, then the
newest work. Note preprints as not yet peer reviewed.

## Read efficiently
Download the PDF and extract text (see the `pdf-toolkit` skill). Read abstract →
introduction's last paragraph (contributions) → figures and tables → conclusion →
method details only where needed.

## Summarise each paper
- Citation (authors, year, title, venue)
- Question and why it matters
- Method in two sentences
- Main results with numbers
- Limitations (stated and your own)
- How it relates to the user's question

## Literature review
Organise by theme or approach, not paper by paper. For each theme: what is agreed,
what is disputed, which methods dominate, and open problems. Cite inline
(Author, Year) and finish with a reference list in the style the user wants (APA if
unspecified). Never invent a citation — every reference must come from a source you
actually retrieved.
