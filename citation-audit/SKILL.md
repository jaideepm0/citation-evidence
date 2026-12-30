---
name: citation-audit
description: Extract a paper's bibliography, check reference identifiers and publication details, and investigate questionable citations using linked evidence. Use for research PDFs, JATS, DOIs, PMC, PubMed, arXiv or OpenReview links.
---

# Audit one paper

Run from the directory containing this file. Use Python 3.10+ with requests and lxml. PDF extraction requires Poppler's pdftotext.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r scripts/requirements.txt
.venv/bin/python scripts/check.py PMC10436578 > report.json
```

Replace the example with the supplied identifier, supported URL or local file. Keep reports outside version control. For a private document, inspect locally first with `--extract-only` on a local file. Online checks send identifiers to scholarly indexes. Add `--search-titles` only when sharing unresolved titles with Crossref is appropriate. Network responses are cached in scripts/.cache for 24 hours. Set CITATION_CACHE to a new directory for a fresh run. Never publish the cache.

1. Read format, warnings, summary and run. Check the title, reference count and a sample of raw entries against the supplied version. A Crossref deposit has no body text. If PDF parsing fails or reference boundaries are wrong, request the actual article or JATS. Never describe excerpts or deposits as a full-text audit.
2. Inspect each flagged entry with its location, raw citation, context, records and findings. Multiple index matches may share upstream data. Count entries once. Report lookup failures separately. No flag means no detected discrepancy within coverage.
3. For metadata, compare author, year, title and version, including online and print dates. For a conflicting identifier, open the linked work and independently search the cited title to establish the intended paper. Preserve both links.
4. For hard-to-find sources check the issuing body or catalogue. An unresolved work stays unresolved. Confirm nonexistent references only with specific evidence such as a publisher notice. Keep original numbering separate from corrected entries.
5. For retractions, read the notice, compare dates and inspect how the paper uses the work. For claim support, read the actual cited passage and its context. A lexical mismatch or absent percentage in an abstract is only a prompt for review.
6. Present the paper's purpose first, then a concise table of location, discrepancy, evidence links and status (confirmed, needs review, unresolved). State remaining gaps. Do not infer AI use or author intent.

For costs, sum run.openalex_reported_usd for reported API usage only. Missing values are unknown. Record other actual charges and human minutes separately. Estimate labor as minutes × hourly rate / 60. Label assumed times and rates. Compare the same scope and quality before claiming savings.

Run offline tests with `cd scripts && python3 -m unittest`. The rules are deterministic for fixed records. Index updates, timeouts and document versions can change results.
