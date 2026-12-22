import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import sitemap from "@/app/sitemap";
import { PRICING } from "@/content/pricing";
import { EXAMPLE_PRICING } from "@/content/pricing.example";
import {
  BANNED_WORDS,
  checkPricing,
  estimate,
  formatMoney,
  pricingIsLive,
  type Pricing,
  type PricingSettings,
} from "@/lib/pricing";
import { PRICING_LIVE, resolvePricingPage } from "@/lib/pricing-page";

const SRC = join(import.meta.dirname, "../src");
const read = (p: string) => readFileSync(join(SRC, p), "utf8");

const complete = (over: Partial<PricingSettings> = {}): PricingSettings => ({
  ...EXAMPLE_PRICING,
  ...over,
});
const ok = (s: PricingSettings): Pricing => {
  const r = checkPricing(s);
  if (!r.ok) throw new Error(r.problems.join("; "));
  return r.pricing;
};

describe("the owner's settings", () => {
  it("are either complete and valid, or the page stays hidden", () => {
    const r = checkPricing(PRICING);
    if (PRICING.publish) expect(r).toMatchObject({ ok: true });
    expect(PRICING_LIVE).toBe(PRICING.publish && r.ok);
  });

  it("put /pricing in the sitemap only when the page is live", () => {
    const urls = sitemap().map((e) => e.url);
    expect(urls.some((u) => u.endsWith("/pricing"))).toBe(PRICING_LIVE);
  });

  it("link to /pricing from the menu and footer only behind the live switch", () => {
    for (const file of ["components/ui/Header.tsx", "components/ui/Footer.tsx"]) {
      const src = read(file);
      expect(src).toMatch(/"\/pricing"/);
      expect(src).toMatch(/PRICING_LIVE \? \(\[\["\/pricing"/);
      expect(src.match(/"\/pricing"/g)).toHaveLength(1);
    }
  });
});

describe("example values", () => {
  it("are valid but never published", () => {
    expect(checkPricing(EXAMPLE_PRICING).ok).toBe(true);
    expect(EXAMPLE_PRICING.publish).toBe(false);
    expect(pricingIsLive(EXAMPLE_PRICING)).toBe(false);
  });
});

describe("checkPricing", () => {
  it("lists every value that is not set", () => {
    const r = checkPricing({
      publish: true,
      currency: null,
      steps: [{ name: null, upToPages: null, pricePerPage: null }],
      minimumOrder: null,
      extraPerPage: { scanned: null, forms: null },
      freeFirstFilePages: null,
      quoteAbovePages: null,
      turnaround: null,
      contactEmail: null,
    });
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.problems).toHaveLength(10);
  });

  it.each<[string, Partial<PricingSettings>, RegExp]>([
    ["an unknown currency", { currency: "DOLLARS" }, /currency/],
    ["a made-up currency code", { currency: "XQQ" }, /currency/],
    ["a negative price", { minimumOrder: -1 }, /minimumOrder/],
    ["fractions of a cent", { minimumOrder: 9.999 }, /whole cents/],
    ["a free price step", { steps: [{ name: "All", upToPages: null, pricePerPage: 0 }] }, /pricePerPage/],
    [
      "a later step that costs more",
      {
        steps: [
          { name: "A", upToPages: 10, pricePerPage: 1 },
          { name: "B", upToPages: null, pricePerPage: 2 },
        ],
      },
      /higher than the step before/,
    ],
    [
      "steps out of order",
      {
        steps: [
          { name: "A", upToPages: 100, pricePerPage: 2 },
          { name: "B", upToPages: 50, pricePerPage: 1 },
          { name: "C", upToPages: null, pricePerPage: 1 },
        ],
      },
      /steps\[1\]\.upToPages/,
    ],
    ["a last step with an end", { steps: [{ name: "A", upToPages: 10, pricePerPage: 1 }] }, /must be null/],
    ["five steps", { steps: Array(5).fill({ name: "A", upToPages: null, pricePerPage: 1 }) }, /four at most/],
    ["half a page", { freeFirstFilePages: 2.5 }, /freeFirstFilePages/],
    ["a bad email", { contactEmail: "not an email" }, /contactEmail/],
    ["a word the site never uses", { turnaround: "guaranteed in 2 days" }, /never uses/],
  ])("rejects %s", (_, over, problem) => {
    const r = checkPricing(complete(over));
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.problems.join("\n")).toMatch(problem);
  });

  it("accepts lower-case currency codes and fills in where each step starts", () => {
    const p = ok(complete({ currency: "eur" }));
    expect(p.currency).toBe("EUR");
    expect(p.steps.map((s) => [s.fromPage, s.upToPages])).toEqual([
      [1, 100],
      [101, 1000],
      [1001, null],
    ]);
  });
});

describe("estimate", () => {
  const p = ok(EXAMPLE_PRICING); // 1.00 up to 100, 0.50 up to 1000, 0.25 after; minimum 10; extras 1.00

  it("prices pages in steps, like tax brackets", () => {
    const e = estimate(p, { pages: 1200 });
    expect(e.kind).toBe("price");
    if (e.kind !== "price") return;
    expect(e.lines.map((l) => [l.pages, l.amount])).toEqual([
      [100, 100],
      [900, 450],
      [200, 50],
    ]);
    expect(e.total).toBe(600);
  });

  it("never charges more per page for a bigger order", () => {
    let last = 0;
    for (let n = 1; n <= 1500; n++) {
      const e = estimate(p, { pages: n });
      if (e.kind !== "price") throw new Error(String(n));
      expect(e.total).toBeGreaterThanOrEqual(last);
      last = e.total;
    }
  });

  it("applies the minimum order", () => {
    const e = estimate(p, { pages: 3 });
    expect(e).toMatchObject({ kind: "price", subtotal: 3, minimumApplied: true, total: 10 });
  });

  it("adds extras for scanned pages and form fields", () => {
    const e = estimate(p, { pages: 50, scannedPages: 5, formPages: 2 });
    expect(e).toMatchObject({ kind: "price", subtotal: 57, total: 57 });
  });

  it("leaves out extras that are 0", () => {
    const q = ok(complete({ extraPerPage: { scanned: 0, forms: 0 } }));
    const e = estimate(q, { pages: 50, scannedPages: 5, formPages: 2 });
    expect(e).toMatchObject({ kind: "price", total: 50 });
    if (e.kind === "price") expect(e.lines).toHaveLength(1);
  });

  it("adds up in whole cents", () => {
    const q = ok(complete({ steps: [{ name: "All", upToPages: null, pricePerPage: 0.1 }], minimumOrder: 0 }));
    const e = estimate(q, { pages: 3 });
    expect(e).toMatchObject({ kind: "price", total: 0.3 });
  });

  it("asks for a quote above the limit, and not when the limit is 0", () => {
    expect(estimate(p, { pages: 5001 })).toEqual({ kind: "quote", pages: 5001 });
    expect(estimate(p, { pages: 5000 }).kind).toBe("price");
    expect(estimate(ok(complete({ quoteAbovePages: 0 })), { pages: 999_999 }).kind).toBe("price");
  });

  it.each([
    [{ pages: 0 }],
    [{ pages: -3 }],
    [{ pages: 1.5 }],
    [{ pages: Number.NaN }],
    [{ pages: 10, scannedPages: 11 }],
    [{ pages: 10, formPages: -1 }],
  ])("explains input it can't price: %j", (input) => {
    expect(estimate(p, input).kind).toBe("invalid");
  });

  it("formats money in the chosen currency", () => {
    expect(formatMoney(1234.5, "USD")).toBe("$1,234.50");
    expect(formatMoney(2, "EUR")).toBe("€2.00");
  });
});

describe("the page", () => {
  it("is hidden unless published, previews the owner's prices, and falls back to example values", () => {
    const draft = complete({ contactEmail: "owner@example.org" });
    expect(resolvePricingPage(PRICING_EMPTY, undefined)).toBeNull();
    expect(resolvePricingPage(draft, undefined)).toBeNull();
    expect(resolvePricingPage(draft, "1")).toMatchObject({ mode: "preview" });
    expect(resolvePricingPage(PRICING_EMPTY, "1")).toMatchObject({ mode: "example" });
    expect(resolvePricingPage({ ...draft, publish: true }, undefined)).toMatchObject({ mode: "live" });
    // publish: true with a value missing still hides the page
    expect(resolvePricingPage({ ...PRICING_EMPTY, publish: true }, undefined)).toBeNull();
  });

  it("never calls a file compliant, guarantees anything, or offers to take payment", () => {
    for (const file of ["app/pricing/page.tsx", "components/pricing/Estimator.tsx"]) {
      const text = read(file)
        .replace(/BANNED_WORDS/g, "")
        .replace(/^\s*(\/\/|\*|\/\*).*$/gm, ""); // comments explain the rule; the copy must follow it
      expect(text).not.toMatch(BANNED_WORDS);
      expect(text).not.toMatch(/\b(stripe|paypal|polar\.sh|checkout|buy now|pay now|add to cart)\b/i);
    }
  });

  it("tells search engines to skip previews", () => {
    expect(read("app/pricing/page.tsx")).toMatch(
      /mode !== "live"\) return \{ \.\.\.base, robots: \{ index: false/,
    );
  });
});

const PRICING_EMPTY: PricingSettings = {
  publish: false,
  currency: null,
  steps: [{ name: null, upToPages: null, pricePerPage: null }],
  minimumOrder: null,
  extraPerPage: { scanned: null, forms: null },
  freeFirstFilePages: null,
  quoteAbovePages: null,
  turnaround: null,
  contactEmail: null,
};

describe("the legal pages match how the service works", () => {
  it("the terms name the same free first file as the prices", () => {
    expect(read("app/terms/page.tsx").replace(/\s+/g, " ")).toContain(
      `one file of up to ${PRICING.freeFirstFilePages} pages fixed free`,
    );
  });

  it("the start script can read the switch that the privacy policy is written from", () => {
    expect(read("content/service.ts")).toMatch(/^export const AI_DRAFTS: boolean = (true|false);$/m);
    expect(readFileSync(join(SRC, "../../../deploy/pc.ps1"), "utf8")).toContain("AI_DRAFTS: boolean = true");
    expect(read("app/privacy/page.tsx")).toContain("AI_DRAFTS");
  });
});
