import { afterEach, describe, expect, it, vi } from "vitest";

import { cloudflareHeaders, headerRules } from "@/lib/site-headers";

const ENGINE = "https://api.example.org";
const value = (rules: ReturnType<typeof headerRules>, source: string, key: string) =>
  rules.find((r) => r.source === source)?.headers.find((h) => h.key === key)?.value;

describe("security headers", () => {
  it("let the checker page connect only to its own site", () => {
    for (const engine of ["", ENGINE]) {
      const csp = value(headerRules(engine), "/:path*", "Content-Security-Policy");
      expect(csp).toContain("connect-src 'self';");
      expect(csp).toContain("frame-ancestors 'none'");
    }
  });

  it("let only the upload page and the review console reach the engine", () => {
    const rules = headerRules(`${ENGINE}/v1`);
    for (const page of ["/upload", "/review"]) {
      expect(value(rules, page, "Content-Security-Policy")).toContain(`connect-src 'self' ${ENGINE};`);
      expect(value(rules, page, "X-Robots-Tag")).toBe("noindex");
    }
  });

  it("name no other site when there is no engine", () => {
    expect(headerRules("")).toHaveLength(1);
    expect(cloudflareHeaders("")).not.toMatch(/upload|review|localhost/);
  });
});

describe("the _headers file for Cloudflare", () => {
  it("takes the site-wide policy off a page before giving it its own, because Cloudflare joins them", () => {
    const upload = cloudflareHeaders(ENGINE)
      .split("\n\n")
      .find((b) => b.startsWith("/upload\n"))!;
    const lines = upload.split("\n").map((l) => l.trim());
    const off = lines.indexOf("! Content-Security-Policy");
    expect(off).toBeGreaterThan(0);
    expect(lines[off + 1]).toMatch(/^Content-Security-Policy: .*api\.example\.org/);
    expect(lines).not.toContain("! X-Robots-Tag");
  });

  it("stays inside Cloudflare's limits (100 rules, 2,000 characters a line)", () => {
    const text = cloudflareHeaders(ENGINE);
    expect(text.split("\n\n").length).toBeLessThanOrEqual(100);
    expect(Math.max(...text.split("\n").map((l) => l.length))).toBeLessThan(2000);
  });
});

describe("a site with no engine", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it.each([
    ["", false],
    [ENGINE, true],
  ])("engine address %j: HAS_ENGINE is %s", async (url, has) => {
    vi.stubEnv("NEXT_PUBLIC_ENGINE_URL", url);
    vi.resetModules();
    expect((await import("@/lib/engine")).HAS_ENGINE).toBe(has);
  });
});
