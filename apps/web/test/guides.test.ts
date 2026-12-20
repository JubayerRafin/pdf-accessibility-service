import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import sitemap from "@/app/sitemap";
import { GUIDES, guideJsonLd, ldJson, relatedGuides } from "@/lib/guides";

const DIR = join(import.meta.dirname, "../src/app/guides");
const read = (slug: string) => readFileSync(join(DIR, slug, "page.mdx"), "utf8");
// Same rule as mdx-components.tsx, which gives each h2 its id.
const slugify = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");

describe("guides", () => {
  it("has ten guides with unique slugs", () => {
    expect(GUIDES).toHaveLength(10);
    expect(new Set(GUIDES.map((g) => g.slug)).size).toBe(10);
  });

  for (const g of GUIDES) {
    describe(g.slug, () => {
      const src = existsSync(join(DIR, g.slug, "page.mdx")) ? read(g.slug) : "";

      it("has a page that uses its own metadata and slug", () => {
        expect(src).not.toBe("");
        expect(src).toContain(`guideMetadata("${g.slug}")`);
        expect(src).toContain(`slug="${g.slug}"`);
      });

      it("has a description that fits a search result", () => {
        expect(g.description.length).toBeGreaterThanOrEqual(70);
        expect(g.description.length).toBeLessThanOrEqual(200);
        expect(g.title.length).toBeLessThanOrEqual(80);
      });

      it("lists every section in its table of contents, in order", () => {
        const headings = [...src.matchAll(/^## (.+)$/gm)].map((m) => slugify(m[1]));
        const toc = [...src.matchAll(/\{ id: "([^"]+)"/g)].map((m) => m[1]);
        expect(toc).toEqual(headings);
        expect(headings.length).toBeGreaterThanOrEqual(4);
      });

      it("cites sources over https", () => {
        const urls = [...src.matchAll(/url: "([^"]+)"/g)].map((m) => m[1]);
        expect(urls.length).toBeGreaterThanOrEqual(3);
        for (const u of urls) expect(u).toMatch(/^https:\/\//);
      });

      it("links only to guides that exist", () => {
        for (const m of src.matchAll(/\(\/guides\/([a-z0-9-]+)\)/g))
          expect(GUIDES.map((x) => x.slug)).toContain(m[1]);
      });

      it("never promises compliance or a certificate", () => {
        const body = src.replace(/sources=\{\[[\s\S]*?\]\}/, "");
        expect(body).not.toMatch(/\bcompliant\b|\bguarantee|\bcertified\b|100% accessible/i);
      });

      it("has valid structured data", () => {
        const [article, crumbs] = JSON.parse(ldJson(guideJsonLd(g.slug)));
        expect(article["@type"]).toBe("Article");
        expect(article.headline).toBe(g.title);
        expect(article.dateModified).toBe(g.checked);
        expect(crumbs.itemListElement).toHaveLength(3);
      });

      it("suggests three other guides", () => {
        const r = relatedGuides(g.slug);
        expect(r).toHaveLength(3);
        expect(r.map((x) => x.slug)).not.toContain(g.slug);
      });
    });
  }

  it("puts every guide in the sitemap", () => {
    const urls = sitemap().map((e) => e.url);
    for (const g of GUIDES) expect(urls.some((u) => u.endsWith(`/guides/${g.slug}`))).toBe(true);
  });

  it("escapes < in structured data so text can't close the script tag", () => {
    expect(ldJson({ a: "</script>" })).not.toContain("<");
  });
});
