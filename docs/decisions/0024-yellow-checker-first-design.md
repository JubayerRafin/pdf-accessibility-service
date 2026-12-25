# 24. A light, yellow design that puts the checker and the service first

Date: 2026-12-23 · Status: accepted · Replaces the dark design of phase 1

**Context.** The first site was near-black navy with cyan accents, code-style lettering, benchmark scores and a
link to the source code. The owner's verdict on seeing it live: it looks machine-made and like a developer's
project, not a business. The buyers are town clerks and school offices. The page also said fixing was "coming
next" when the engine already did it, and offered no way to ask for a price.

**Options.** Three light directions were drawn: green with the service first, black and yellow with the checker
first, plum with the process first. The owner chose black and yellow.

**Decision.**

- **Order of the home page:** the checker, the fixing service with a quote link, how it works, the deadline, and
  who runs it. When the checker finds problems, the result offers a quote too. Quotes are email links, so the
  site still stores and sends nothing.
- **Colour:** black on white, with yellow `#FFD23F` as a background only. Black on it has a contrast of 13:1; yellow
  text on white would fail, so it is never used for text.
- **Type:** Schibsted Grotesk (OFL), self-hosted, one 41 KB file.
- **Measured numbers** moved from the home page to `/how-we-check`, in sentences, next to what only a person can
  judge. The code link is off the site.
- **Motion:** the scroll scene is gone, and GSAP with it. The "Reduce motion" switch moved to the footer.
- **Name:** the header, page titles and structured data say Readable PDFs.

**Consequences.** Every page changes, because they share the colour settings. No customer names, reviews or
counts are shown until there are real ones.
