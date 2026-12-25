import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { join } from "node:path";

const SAMPLES = join(import.meta.dirname, "../../../reference/pdf-a11y-prototype/samples");
const GUIDE_SLUGS = [
  "accessible-pdf-basics",
  "ada-title-ii-pdf-rules",
  "ada-title-ii-old-pdfs",
  "pdf-accessibility-standards",
  "check-pdf-accessibility",
  "accessible-pdf-from-word",
  "pdf-alt-text",
  "accessible-pdf-tables",
  "scanned-pdf-accessibility",
  "accessible-pdf-forms",
];
const PAGES = [
  "/",
  "/how-we-check",
  "/privacy",
  "/terms",
  "/guides",
  ...GUIDE_SLUGS.map((s) => `/guides/${s}`),
];

async function axe(page: Page) {
  const r = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"])
    .analyze();
  return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

for (const path of PAGES) {
  test(`no axe violations on ${path}`, async ({ page }) => {
    await page.goto(path);
    expect(await axe(page)).toEqual([]);
  });

  test(`no axe violations on ${path} with reduced motion`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(path);
    expect(await axe(page)).toEqual([]);
  });

  test(`no sideways scrolling on ${path}`, async ({ page }) => {
    await page.goto(path);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
}

test("checker reports on an uploaded PDF and has no axe violations", async ({ page }) => {
  await page.goto("/");
  await page.locator("#check input[type=file]").setInputFiles(join(SAMPLES, "3-untagged-report.pdf"));
  await expect(page.getByRole("status").first()).toContainText("Done. Score", { timeout: 30_000 });
  await expect(page.getByRole("heading", { name: /Result for 3-untagged-report.pdf/ })).toBeFocused();
  await expect(page.getByRole("region", { name: "Problems", exact: true })).toContainText("The PDF has tags");
  await page.waitForTimeout(1500); // let the list finish its entrance before measuring contrast
  expect(await axe(page)).toEqual([]);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download report (HTML)" }).click();
  expect((await download).suggestedFilename()).toBe("3-untagged-report-accessibility-report.html");
});

test("focus moves to the result even when the browser draws no frame in time", async ({ page }) => {
  // a busy computer: animation frames asked for never come
  await page.addInitScript(() => {
    window.requestAnimationFrame = () => 0;
  });
  await page.goto("/");
  await page.locator("#check input[type=file]").setInputFiles(join(SAMPLES, "3-untagged-report.pdf"));
  await expect(page.getByRole("heading", { name: /Result for/ })).toBeFocused({ timeout: 30_000 });
});

test("a file with problems leads to the fixing service", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Try a broken sample" }).click();
  const offer = page.locator("#check").getByRole("link", { name: "Get a quote" });
  await expect(offer).toHaveAttribute("href", /^mailto:hello@readablepdfs\.com\?subject=/, {
    timeout: 30_000,
  });
});

test("the site presents a business, not a code project", async ({ page }) => {
  for (const path of ["/", "/how-we-check", "/guides"]) {
    await page.goto(path);
    await expect(page.getByRole("banner").getByRole("link", { name: "Readable PDFs" })).toBeVisible();
    await expect(page.locator('a[href*="github.com/JubayerRafin"]')).toHaveCount(0);
    await expect(page.getByRole("contentinfo")).toContainText("hello@readablepdfs.com");
  }
  // the header's links land on real sections
  await page.goto("/");
  for (const id of ["check", "fix", "contact"]) await expect(page.locator(`#${id}`)).toHaveCount(1);
});

test("the main menu leads to See it work", async ({ page }) => {
  await page.goto("/");
  const menu = page.getByRole("navigation", { name: "Main" });
  await menu.getByRole("link", { name: "See it work" }).click();
  await expect(page).toHaveURL(/\/see-it-work$/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});

test("privacy and terms are finished pages, linked from every page", async ({ page }) => {
  await page.goto("/");
  for (const name of ["Privacy", "Terms"])
    await expect(page.getByRole("contentinfo").getByRole("link", { name })).toBeVisible();
  for (const path of ["/privacy", "/terms"]) {
    await page.goto(path);
    await expect(page.locator("main")).toContainText("hello@readablepdfs.com");
    await expect(page.locator("main")).not.toContainText(/to fill|draft|not built yet|compliant/i);
    const toc = page.getByRole("navigation", { name: "On this page" }).getByRole("link");
    const hrefs = await toc.evaluateAll((as) => as.map((a) => a.getAttribute("href")));
    expect(hrefs.length).toBeGreaterThanOrEqual(10);
    for (const h of hrefs) await expect(page.locator(`h2${h}`)).toHaveCount(1);
  }
});

test("checker explains a password-protected file", async ({ page }) => {
  await page.goto("/");
  await page.locator("#check input[type=file]").setInputFiles(join(SAMPLES, "6-password-protected.pdf"));
  await expect(page.locator("#check [role=alert]")).toContainText("needs a password", { timeout: 20_000 });
});

test("checker works with the keyboard only", async ({ page, isMobile }) => {
  test.skip(isMobile, "keyboard test runs on desktop");
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
  const sample = page.getByRole("button", { name: "Try a tagged sample" });
  for (let i = 0; i < 25 && !(await sample.evaluate((el) => el === document.activeElement)); i++)
    await page.keyboard.press("Tab");
  await expect(sample).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status").first()).toContainText("Done. Score", { timeout: 30_000 });
});

test("reduce motion toggle is remembered", async ({ page }) => {
  await page.goto("/");
  const toggle = page.getByRole("switch", { name: "Reduce motion" });
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await toggle.click();
  await expect(page.locator("html")).toHaveAttribute("data-motion", "reduce");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-motion", "reduce");
  await expect(page.getByRole("switch", { name: "Reduce motion" })).toHaveAttribute("aria-checked", "true");
});

test("system reduced motion turns off smooth scrolling", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-motion", "reduce");
  await page.waitForTimeout(500);
  await expect(page.locator("html")).not.toHaveClass(/lenis/);
});

test("content is in the HTML without JavaScript", async ({ browser }) => {
  const ctx = await browser.newContext({ javaScriptEnabled: false });
  const page = await ctx.newPage();
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "How it works" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Get a quote" })).toBeVisible();
  await page.goto("/how-we-check");
  await expect(page.getByText(/agreed in [\d.]+% of/)).toBeVisible();
  await ctx.close();
});

test("buttons are big enough to tap", async ({ page, isMobile }) => {
  test.skip(!isMobile, "tap targets are checked on the phone");
  await page.goto("/");
  for (const name of ["Try a tagged sample", "Try a broken sample", "Get a quote"]) {
    const el = page.getByRole(name === "Get a quote" ? "link" : "button", { name, exact: true }).first();
    const box = await el.boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(44);
  }
});

for (const slug of GUIDE_SLUGS) {
  test(`guide ${slug} has one heading 1, working section links, structured data and a canonical link`, async ({
    page,
  }) => {
    await page.goto(`/guides/${slug}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    const h1 = (await page.getByRole("heading", { level: 1 }).textContent())?.trim();
    // every "On this page" link lands on a heading
    const hrefs = await page
      .getByRole("navigation", { name: "On this page" })
      .getByRole("link")
      .evaluateAll((as) => as.map((a) => a.getAttribute("href")));
    expect(hrefs.length).toBeGreaterThanOrEqual(6);
    for (const h of hrefs) await expect(page.locator(`h2${h}`)).toHaveCount(1);
    const ld = await page.locator('script[type="application/ld+json"]').first().textContent();
    const [article] = JSON.parse(ld!);
    expect(article.headline).toBe(h1);
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
      "href",
      new RegExp(`/guides/${slug}$`),
    );
    await expect(page.getByRole("heading", { name: "Sources" })).toBeVisible();
  });
}

test("guides page lists all ten guides", async ({ page }) => {
  await page.goto("/guides");
  for (const slug of GUIDE_SLUGS) await expect(page.locator(`main a[href="/guides/${slug}"]`)).toHaveCount(1);
});

test("sitemap and robots list the guides", async ({ request }) => {
  const xml = await (await request.get("/sitemap.xml")).text();
  for (const slug of GUIDE_SLUGS) expect(xml).toContain(`/guides/${slug}</loc>`);
  const robots = await (await request.get("/robots.txt")).text();
  expect(robots).toContain("Sitemap:");
  expect(robots).toContain("Disallow: /review");
});

test("a wrong address gets a page that says so and leads back", async ({ page }) => {
  const res = await page.goto("/no-such-page");
  expect(res!.status()).toBe(404);
  await expect(page).toHaveTitle(/Page not found/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("This page doesn't exist.");
  expect(await axe(page)).toEqual([]);
  await page.locator("main").getByRole("link", { name: "Check a PDF for free" }).click();
  await expect(page.getByRole("button", { name: "Try a broken sample" })).toBeVisible();
});

test("every page has a picture for shared links, and old browsers get an icon", async ({ page, request }) => {
  for (const path of [...PAGES, "/see-it-work"]) {
    const html = await (await request.get(path)).text();
    expect(html, path).toMatch(/<meta property="og:image" content="[^"]*\/share\.png"/);
    expect(html, path).toContain('<meta name="twitter:card" content="summary_large_image"');
  }
  await page.goto("/");
  const image = await page.locator('meta[property="og:image"]').first().getAttribute("content");
  const { pathname, search } = new URL(image!);
  expect((await request.get(pathname + search)).headers()["content-type"]).toBe("image/png");
  expect((await request.get("/favicon.ico")).status()).toBe(200);
});

test("guides offer to do the work, with the questions already in the email", async ({ page }) => {
  await page.goto("/guides/pdf-alt-text");
  const offer = page.getByRole("region", { name: "Rather have it done for you?" });
  await expect(offer).toContainText("$2.50 a page");
  const href = await offer.getByRole("link", { name: "Get a quote" }).getAttribute("href");
  const mail = new URL(href!);
  expect(mail.pathname).toBe("hello@readablepdfs.com");
  expect(mail.searchParams.get("body")).toContain("About how many PDFs or pages:");
});

test("the home page tells search engines what the business sells", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("main section").first()).toContainText("we can fix the file for $2.50 a page");
  const data = JSON.parse((await page.locator('script[type="application/ld+json"]').textContent())!);
  expect(data.map((d: { "@type": string }) => d["@type"])).toEqual(["WebSite", "Organization", "Service"]);
  expect(data[2].offers.priceSpecification.price).toBe(2.5);
});
