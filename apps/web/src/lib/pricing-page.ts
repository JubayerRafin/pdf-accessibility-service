import { PRICING } from "@/content/pricing";
import { EXAMPLE_PRICING } from "@/content/pricing.example";
import { checkPricing, pricingIsLive, type Pricing, type PricingSettings } from "@/lib/pricing";

/** True when the owner has set every price and `publish: true`: the page is linked and listed. */
export const PRICING_LIVE = pricingIsLive(PRICING);

export type PricingMode = "live" | "preview" | "example";

/**
 * What the pricing page shows, decided at build time:
 * - "live": the owner's prices, published.
 * - "preview" (PRICING_PREVIEW=1, owner's prices complete but not published): his prices with a
 *   preview banner, for him to look at before publishing.
 * - "example" (PRICING_PREVIEW=1, owner's prices incomplete): test values with a banner that says
 *   they are not prices; used by CI to test the page.
 * - null: the page does not exist (404).
 * Preview and example pages tell search engines not to index them and are never linked.
 */
export function pricingForPage(
  env: string | undefined = process.env.PRICING_PREVIEW,
): { mode: PricingMode; pricing: Pricing } | null {
  return resolvePricingPage(PRICING, env);
}

/** The same decision for any settings (tested in test/pricing.test.ts). */
export function resolvePricingPage(
  settings: PricingSettings,
  env: string | undefined,
  example: PricingSettings = EXAMPLE_PRICING,
): { mode: PricingMode; pricing: Pricing } | null {
  const own = checkPricing(settings);
  if (pricingIsLive(settings) && own.ok) return { mode: "live", pricing: own.pricing };
  if (env !== "1") return null;
  if (own.ok) return { mode: "preview", pricing: own.pricing };
  const ex = checkPricing(example);
  if (!ex.ok) throw new Error(`example pricing is invalid: ${ex.problems.join("; ")}`);
  return { mode: "example", pricing: ex.pricing };
}
