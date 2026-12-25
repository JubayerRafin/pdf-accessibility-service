import { expect, test } from "@playwright/test";

// The site as Cloudflare serves it: plain files in Cloudflare's own runtime, no Next.js server.
//   pnpm build:cloudflare && pnpm preview:cloudflare
//   CLOUDFLARE=1 BASE_URL=http://localhost:8787 pnpm test:e2e e2e/cloudflare.spec.ts e2e/site.spec.ts
test.skip(process.env.CLOUDFLARE !== "1", "needs the Cloudflare build: set CLOUDFLARE=1 and BASE_URL");

test("every page carries the security headers", async ({ request }) => {
  for (const path of ["/", "/how-we-check", "/pricing", "/privacy", "/terms", "/guides", "/guides/pdf-alt-text"]) {
    const res = await request.get(path);
    expect(res.status(), path).toBe(200);
    const h = res.headers();
    expect(h["content-security-policy"], path).toContain("connect-src 'self';");
    expect(h["x-content-type-options"], path).toBe("nosniff");
    expect(h["referrer-policy"], path).toBe("no-referrer");
    expect(h["strict-transport-security"], path).toBe("max-age=31536000");
    expect(h["permissions-policy"], path).toContain("camera=()");
    expect(h["x-robots-tag"], path).toBeUndefined();
  }
});

test("pages that aren't open yet are a real 404, with the site's own page", async ({ page }) => {
  for (const path of ["/upload", "/review", "/no-such-page"]) {
    const res = await page.goto(path);
    expect(res!.status(), path).toBe(404);
    await expect(page.getByRole("link", { name: "Readable PDFs" }).first()).toBeVisible();
  }
});

test("scripts are kept by the browser, pages are not", async ({ request }) => {
  const res = await request.get("/");
  expect(res.headers()["cache-control"]).toContain("max-age=0");
  const script = (await res.text()).match(/\/_next\/static\/[^"]+\.js/)![0];
  expect((await request.get(script)).headers()["cache-control"]).toBe("public, max-age=31536000, immutable");
});

test("links, sitemap and robots.txt use the real address", async ({ request }) => {
  const guide = await (await request.get("/guides/pdf-alt-text")).text();
  expect(guide).toContain('<link rel="canonical" href="https://readablepdfs.com/guides/pdf-alt-text"');
  expect(await (await request.get("/robots.txt")).text()).toContain("https://readablepdfs.com/sitemap.xml");
  const sitemap = await (await request.get("/sitemap.xml")).text();
  expect(sitemap).toContain("<loc>https://readablepdfs.com");
  expect(sitemap).not.toContain("localhost");
});

test("the checker works under the security policy", async ({ page }) => {
  const blocked: string[] = [];
  page.on("console", (m) => m.text().includes("Content Security Policy") && blocked.push(m.text()));
  await page.goto("/");
  await page.getByRole("button", { name: "Try a broken sample" }).click();
  await expect(page.getByRole("status").first()).toContainText("Done. Score", { timeout: 30_000 });
  expect(blocked).toEqual([]);
});
