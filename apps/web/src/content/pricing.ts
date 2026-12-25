import type { PricingSettings } from "../lib/pricing";

/**
 * YOUR PRICES. This is the only place to set them (step 6 of docs/launch-checklist.md).
 *
 * While any value below is null, or `publish` is false, the pricing page does not exist on the
 * live site: /pricing answers "not found", and no menu, footer or sitemap links to it.
 *
 *   1. Fill in every null. Amounts are in `currency`, with at most two decimals.
 *   2. Run `pnpm --filter web pricing:check` to see what is still missing or wrong.
 *   3. Look at the page with your numbers: `PRICING_PREVIEW=1 pnpm --filter web dev`, then open
 *      http://localhost:3000/pricing (a "Preview" banner shows, and search engines are told to skip it).
 *   4. Set `publish: true`, commit, let CI pass, and rebuild the website image on the server.
 *
 * The engine's quote endpoint has its own two numbers (A11Y_PRICE_PER_PAGE_USD and
 * A11Y_MIN_ORDER_USD in deploy/.env). The site does not use it, but if you do, keep them the same.
 */
export const PRICING: PricingSettings = {
  publish: true,

  // ISO 4217 code, for example "USD".
  currency: "USD",

  // Price per page, in steps (like tax brackets, so there are no jumps). One to four steps.
  // Every step but the last says where it ends; the last covers every page after.
  // Pilot prices, set 2026-12-23: below the published prices for work a person reviews (about $4 to
  // $11.50 a page) and above automatic-only services (from $0.30). See docs/competitors.md.
  steps: [
    { name: "First 500 pages", upToPages: 500, pricePerPage: 2.5 },
    { name: "Every page after that", upToPages: null, pricePerPage: 1.75 },
  ],

  // Smallest amount for one order. 0 for none.
  minimumOrder: 25,

  // Extra per page, added to the step price. 0 for no extra.
  extraPerPage: { scanned: 1, forms: 1 },

  // Pages in a free first file for a new client. 0 if there is no free first file.
  freeFirstFilePages: 10,

  // Orders with more pages than this get "ask for a quote" instead of an estimate. 0 for no limit.
  quoteAbovePages: 2000,

  // When fixed files are ready, as it should read after "Ready": for example "within 3 business days".
  turnaround: "within 5 business days",

  // Where people ask for a quote or their free file (shown as an email link; no payment buttons).
  contactEmail: "hello@readablepdfs.com",
};
