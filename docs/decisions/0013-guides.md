# 13. Ten plain-language guides, each checked against primary sources

Date: 2026-12-20 · Status: accepted

**Context.** People who need PDF accessibility help find it by searching: "how to make a PDF accessible",
"ADA Title II PDF deadline", "do old PDFs need to be accessible", "alt text for charts". The likely buyers are
small public bodies (councils, school districts, libraries, special districts), nonprofits and small
businesses. The site had one placeholder guide. Guides that bring in search traffic only help if they are right:
a wrong deadline or an overpromise does more harm than no page.

**Research.** No keyword-volume tool was available, so topics came from what the rules and the people they
cover ask about: the U.S. Justice Department's ADA Title II rule and its guidance (small entity guide, first
steps, the April 2026 deadline extension in the Federal Register), the Revised Section 508 Standards, the
European Accessibility Act (Directive (EU) 2019/882 and Ireland's microenterprise guidance), the W3C's WCAG 2.2
and PDF techniques, the PDF Association on PDF/UA and the Matterhorn Protocol, Microsoft's and Adobe's own
help pages, and the questions public bodies raise about large PDF archives. Facts that changed recently and
matter most were checked at the source on 2026-12-20, notably:

- Title II deadlines are now 26 April 2027 (population 50,000 or more) and 26 April 2028 (smaller and special
  districts), moved by the interim final rule of 20 April 2026 (91 FR, doc. 2026-07663). The rule's standard
  (WCAG 2.1 AA) and exceptions did not change; the Department says it may propose changes to the substantive
  requirements, so the guides say to check ADA.gov.
- The exceptions for old PDFs are quoted from the Justice Department's small entity guide, with its own
  examples, rather than paraphrased.
- PAC is free and Windows-only (Windows 10 and 11); NVDA is free for Windows; veraPDF is open source.

**Topics chosen** (slug: who it is for):

1. `accessible-pdf-basics`: the ten-item checklist, and what tools can and can't check.
2. `ada-title-ii-pdf-rules`: who the rule covers, the deadlines, how to work out your population.
3. `ada-title-ii-old-pdfs`: the archive and preexisting document exceptions, with a plan for big archives.
4. `pdf-accessibility-standards`: WCAG, PDF/UA, ADA Titles II and III, Section 508 and the EAA on one page.
5. `check-pdf-accessibility`: a fifteen-minute check with free tools, and the manual part.
6. `accessible-pdf-from-word`: headings, lists, alt text, tables, and the one save setting that keeps tags.
7. `pdf-alt-text`: kinds of picture, how to write descriptions, charts and maps, AI drafts.
8. `accessible-pdf-tables`: header cells, simple design, fixing and checking.
9. `scanned-pdf-accessibility`: what OCR adds and what it leaves undone.
10. `accessible-pdf-forms`: field names (tooltips), tab order, print-and-sign forms, when a web form is better.

**Rules for the text.** Plain English, short sentences, U.S. spelling (the readers are mostly U.S. public
bodies). Every guide lists its sources with links and the date it was checked. No guide says a file or service
is "compliant", guarantees anything, or gives legal advice; borderline cases point to the reader's attorney.
Each guide says what automated tools can't check and ends with the free checker. A unit test fails the build if
a guide uses "compliant", "guarantee" or "certified", links to a guide that doesn't exist, cites a source that
isn't https, or has a table of contents that doesn't match its headings.

**Search and speed.** Each guide has its own title, meta description, canonical link, Open Graph tags and
schema.org `Article` and `BreadcrumbList` data; the guides page has a `CollectionPage` with an `ItemList`. A
sitemap (`/sitemap.xml`) and `robots.txt` (which keeps `/review` out) are generated at build time. Links use
`NEXT_PUBLIC_SITE_URL`, which must be set to the real domain before launch; until then they point at
localhost. Guides are static HTML with no new JavaScript beyond the checker that every guide already embeds;
Lighthouse (accessibility 100, LCP under 2.5 s) and axe run on all ten in CI.

**Review.** Deadlines and rules can change. Each guide's `checked` date in `apps/web/src/lib/guides.ts` should
be updated only after its facts are checked again; the Title II pages need a look whenever the Justice
Department publishes anything new on the web rule.
