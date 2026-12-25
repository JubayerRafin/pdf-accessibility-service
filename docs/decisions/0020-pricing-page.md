# 20. A pricing page that waits for the owner's prices

Date: 2026-12-21 · Status: accepted

**Context.** The competitor research ([competitors.md](../competitors.md)) found that this service is the only
option with no public price. Automatic-only services sell at about $0.30 to $2 a page and services with people at
$4 to $13 a page for ordinary pages; a service with machine speed and a person's check sits between them. TabNav
shows its price on the site and gives the first file free. But choosing prices is the owner's decision (step 6 of
the [launch checklist](../launch-checklist.md)), and no payment provider is chosen yet. So the page has to be
finished now, with no number in it, and must not appear until the owner fills the numbers in.

**Decision.**

- **Settings in one typed file**, `apps/web/src/content/pricing.ts`, read at build time. Every value starts as
  `null`. A file in the repository (rather than environment variables on the server) means every price change is
  reviewed in a commit, checked by the tests in CI before it reaches the server, and the page stays fully static:
  the header, footer and sitemap can show or hide the link without making any page render per request, and the
  landing page sends no extra JavaScript (140.7 KiB gzipped with this change, budget 145).
- **Hidden until published.** The page exists only when every value passes `checkPricing` *and*
  `publish: true`. Otherwise `/pricing` is a 404, and nothing links to it or lists it. Both conditions, so a
  half-filled file can never go live and a complete one waits for the owner's word.
- **Preview without publishing.** `PRICING_PREVIEW=1` at build time shows the owner's prices if they are
  complete, or test values from `pricing.example.ts` if not, with a banner ("Preview" or "Example prices, not real
  ones"), `noindex`, and no links to it. CI uses this to run axe, the browser tests and Lighthouse on the page on
  every change, before any price exists.
- **Price model: per page, in steps.** One to four steps priced like tax brackets (pages 1 to 100 at one price,
  the next pages at the next), so there is no jump where 501 pages cost less than 500. Later steps may not cost
  more per page. On top: a minimum order, extras per page for scanned pages and pages with form fields (the two
  kinds competitors charge more for), an optional free first file, and a page count above which people ask for a
  quote. `0` means "none" for each, so "not decided" (`null`) and "not offered" (`0`) are different.
- **An estimator**, the page's one small client component, works out an order from the same `estimate()`
  function the tests check to the cent (amounts summed in whole cents). It says it is an estimate, not an invoice.
- **No payments.** The calls to action are an email link for a quote or a free first file. There are no buy or
  pay buttons and no provider code; a test fails if payment wording appears.
- **Wording.** The page never calls a file "compliant" or guarantees anything; the settings check refuses those
  words in the owner's text too, and a test checks the page source. The question "Can you promise my files meet
  the law?" is answered honestly: no one can from automated checks alone.

**Design.** The site's own: light, with a yellow band on each price card ([ADR 24](0024-yellow-checker-first-design.md)). The
cards rise in once (translate and opacity only); the heading and intro are not animated, so the largest paint is
not delayed, and the motion is off with reduced motion. Questions use native `<details>`, which work without
JavaScript and with the keyboard.

**Consequences.** The engine's quote endpoint keeps its own two placeholder numbers (`A11Y_PRICE_PER_PAGE_USD`,
`A11Y_MIN_ORDER_USD`); the site doesn't use it, and the checklist says to keep them the same if it is ever used.
A yearly plan or per-client price is handled by quote for now; if the owner wants plans by subscription, the
settings and cards would need a new shape, along with the payment provider.
