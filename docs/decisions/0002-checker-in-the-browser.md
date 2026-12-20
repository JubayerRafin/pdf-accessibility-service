# 2. The checker runs in the browser, in a Web Worker

Date: 2026-12-20 · Status: accepted

**Context.** Public bodies hesitate to upload documents to an unknown site. **Decision.** Parse the PDF with
pdf.js 6.5 (content) and pdf-lib 1.17 (structure) inside a Web Worker; pdf.js runs in its "fake worker" mode in
that worker. A strict Content Security Policy (`connect-src 'self'`) backs the "never uploaded" promise.
**Alternatives.** Server-side checking with veraPDF: more rules, but needs uploads. **Consequences.** About 25
checks instead of veraPDF's ~100 rules; files up to 100 MB; the first 150 pages are read in full.
