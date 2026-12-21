import type { PricingSettings } from "../lib/pricing";

/**
 * TEST VALUES, NOT PRICES. Used only to preview and test the pricing page while the real settings
 * in pricing.ts are incomplete (PRICING_PREVIEW=1, and the pricing browser tests in CI). The page
 * then shows a banner saying the prices are examples, and it is never linked or listed. Round
 * numbers on purpose: they are not a suggestion. The research for choosing real prices is in
 * docs/competitors.md.
 */
export const EXAMPLE_PRICING: PricingSettings = {
  publish: false,
  currency: "USD",
  steps: [
    { name: "First pages", upToPages: 100, pricePerPage: 1 },
    { name: "Next pages", upToPages: 1000, pricePerPage: 0.5, note: "Example step" },
    { name: "Large orders", upToPages: null, pricePerPage: 0.25 },
  ],
  minimumOrder: 10,
  extraPerPage: { scanned: 1, forms: 1 },
  freeFirstFilePages: 10,
  quoteAbovePages: 5000,
  turnaround: "within 1 business day",
  contactEmail: "you@example.org",
};
