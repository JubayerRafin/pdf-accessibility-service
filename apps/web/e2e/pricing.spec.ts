import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { PRICING } from "../src/content/pricing";
import { EXAMPLE_PRICING } from "../src/content/pricing.example";
import { checkPricing, estimate, formatMoney, pricingIsLive } from "../src/lib/pricing";

// The same decision the page makes at build time (src/lib/pricing-page.ts). CI runs this file twice:
// against the normal build (page hidden until the owner publishes prices) and against a build made
// with PRICING_PREVIEW=1 (the page with example values, or the owner's own before publishing).
const LIVE = pricingIsLive(PRICING);
const PREVIEW = process.env.PRICING_PREVIEW === "1";
const SHOWN = LIVE || PREVIEW;
const own = checkPricing(PRICING);
const MODE = LIVE ? "live" : own.ok ? "preview" : "example";
const checked = checkPricing(own.ok ? PRICING : EXAMPLE_PRICING);
if (!checked.ok) throw new Error("pricing settings do not check out");
const P = checked.pricing;

async function axe(page: Page) {
  const r = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"])
    .analyze();
  return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

test.describe("pricing page hidden until prices are set", () => {
  test.skip(SHOWN, "the page is shown in this build");

  test("answers not found and is not linked or listed", async ({ page, request }) => {
    expect((await request.get("/pricing")).status()).toBe(404);
    await page.goto("/");
    await expect(page.locator('a[href="/pricing"]')).toHaveCount(0);
    expect(await (await request.get("/sitemap.xml")).text()).not.toContain("/pricing");
  });
});

test.describe("pricing page", () => {
  test.skip(!SHOWN, "the page is hidden until the owner sets prices (src/content/pricing.ts)");

  test("has no axe violations", async ({ page }) => {
    await page.goto("/pricing");
    await page.waitForTimeout(1200); // let the cards finish rising before measuring contrast
    expect(await axe(page)).toEqual([]);
  });

  test("has no axe violations with reduced motion, and the questions open", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/pricing");
    for (const d of await page.locator("details").all()) await d.locator("summary").click();
    expect(await axe(page)).toEqual([]);
  });

  test("has no sideways scrolling", async ({ page }) => {
    await page.goto("/pricing");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });

  test("shows the prices without JavaScript", async ({ browser }) => {
    const ctx = await browser.newContext({ javaScriptEnabled: false });
    const page = await ctx.newPage();
    await page.goto("/pricing");
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    for (const s of P.steps)
      await expect(page.getByText(formatMoney(s.pricePerPage, P.currency)).first()).toBeVisible();
    await ctx.close();
  });

  test("says when the prices are not live, and keeps previews out of search", async ({ page }) => {
    await page.goto("/pricing");
    const robots = page.locator('meta[name="robots"]');
    if (MODE === "live") {
      await expect(robots).toHaveCount(0);
      await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", /\/pricing$/);
      await expect(
        page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Pricing" }),
      ).toBeVisible();
    } else {
      await expect(robots).toHaveAttribute("content", /noindex/);
      await expect(
        page.getByText(MODE === "example" ? "Example prices, not real ones." : "Preview."),
      ).toBeVisible();
      await expect(page.locator('header a[href="/pricing"], footer a[href="/pricing"]')).toHaveCount(0);
    }
  });

  test("works out an estimate as you type", async ({ page }) => {
    await page.goto("/pricing");
    const summary = page.getByTestId("estimate-summary");
    const pages = page.getByLabel("Pages in total");
    const expectFor = async (n: number, scanned = 0) => {
      const e = estimate(P, { pages: n, scannedPages: scanned });
      if (e.kind === "price") await expect(summary).toContainText(formatMoney(e.total, P.currency));
      else if (e.kind === "quote") await expect(summary).toContainText("ask for a quote");
    };
    await pages.fill("1200");
    await expectFor(1200);
    if (MODE === "example") await expect(summary).toHaveText("Estimate for 1,200 pages: $600.00.");
    await pages.fill("1");
    await expectFor(1);
    if (P.minimumOrder > 0) await expect(summary).toContainText("minimum order");
    if (P.extraPerPage.scanned > 0) {
      await pages.fill("40");
      await page.getByLabel("Of these, scanned pages").fill("4");
      await expectFor(40, 4);
      await page.getByLabel("Of these, scanned pages").fill("41");
      await expect(summary).toContainText("can't be more than it");
      await page.getByLabel("Of these, scanned pages").fill("0");
    }
    if (P.quoteAbovePages > 0) {
      await pages.fill(String(P.quoteAbovePages + 1));
      await expect(summary).toContainText("ask for a quote");
    }
    await pages.fill("");
    await expect(summary).toHaveText("Enter at least 1 page.");
  });

  test("the estimate works with the keyboard only", async ({ page, isMobile }) => {
    test.skip(isMobile, "keyboard test runs on desktop");
    await page.goto("/pricing");
    const input = page.getByLabel("Pages in total");
    for (let i = 0; i < 30 && !(await input.evaluate((el) => el === document.activeElement)); i++)
      await page.keyboard.press("Tab");
    await expect(input).toBeFocused();
    await page.keyboard.press("End");
    for (let i = 0; i < 6; i++) await page.keyboard.press("Backspace");
    await page.keyboard.type("250");
    const e = estimate(P, { pages: 250 });
    if (e.kind === "price")
      await expect(page.getByTestId("estimate-summary")).toContainText(formatMoney(e.total, P.currency));
  });

  test("asks by email, and offers no payment", async ({ page }) => {
    await page.goto("/pricing");
    await expect(page.getByRole("link", { name: "Ask for a quote" })).toHaveAttribute(
      "href",
      new RegExp(`^mailto:${P.contactEmail.replace(/[.]/g, "\\.")}\\?subject=`),
    );
    await expect(page.getByRole("button", { name: /buy|pay|checkout|subscribe/i })).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText(/compliant|guarantee/i);
  });

  test("buttons and fields are big enough to tap", async ({ page, isMobile }) => {
    test.skip(!isMobile, "tap targets are checked on the phone");
    await page.goto("/pricing");
    for (const el of [
      page.getByRole("link", { name: "Ask for a quote" }),
      page.getByLabel("Pages in total"),
      page.locator("summary").first(),
    ]) {
      const box = await el.boundingBox();
      expect(box!.height).toBeGreaterThanOrEqual(44);
    }
  });
});
