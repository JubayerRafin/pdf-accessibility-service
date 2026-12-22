# 25. The pilot: email in, engine on the owner's PC, prices published

Date: 2026-12-23. Status: accepted.

**Context.** The website is live. The first clients should be served without renting a server, by one person.

**Decision.**

- **Files arrive by email.** The public site has no upload page. No server has to be open to the internet.
- **The engine runs in Docker on the owner's PC** with `deploy/pc.ps1`, on top of the server's `compose.yaml`, bound
  to this computer only ([run-on-your-pc.md](../run-on-your-pc.md)). Running it straight on Windows was rejected: the
  per-file sandbox needs Linux.
- **Prices:** $2.50 a page for the first 500 pages, $1.75 after, $1 more for scanned pages and for pages with form
  fields, $25 minimum, first file free up to 10 pages, ready within 5 business days, quotes above 2,000 pages.
  Published prices for work a person reviews start at about $4 a page; automatic-only services start at $0.30
  ([competitors.md](../competitors.md)). A new business without references prices under the first group. It stays
  above the second because a person checks every file.
- **API cost is covered.** A drafted picture description costs $0.02 to $0.07 (ADR 14), 1 to 4% of the lowest page
  price for a page with one picture. The $1 cap per file limits what a free first file can cost.
- **Payment after delivery, by invoice.** No payment provider is connected to the site.
- **Privacy policy and terms are published.** They describe this setup. `AI_DRAFTS` in
  `apps/web/src/content/service.ts` changes the policy when the Claude API is switched on, and the start script
  refuses a key until then.

**Trade-offs.** The PC must be on to work and to delete files, so the policy promises 14 days for the engine's 7.
Email limits attachment size (about 25 MB), so larger jobs come from a web address. Review time, not computer time,
limits how many pages fit in a week.

**Measure.** For each pilot job, note pages, review minutes and API cost, then set the prices again after five jobs.
