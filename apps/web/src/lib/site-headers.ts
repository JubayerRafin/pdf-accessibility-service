/**
 * The security headers, in one place for both ways the site is served: by `next start` (through
 * next.config.ts) and as plain files on Cloudflare (through the `_headers` file that
 * scripts/build-cloudflare.ts writes).
 */
export interface HeaderRule {
  source: string;
  headers: { key: string; value: string }[];
}

const CSP = "Content-Security-Policy";

// connect-src 'self' means the page cannot send a file to any other site, even by mistake.
const csp = (connect = "'self'") =>
  [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src ${connect}`,
    "worker-src 'self' blob:",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join("; ");

/** Pages that talk to the engine. Without an engine they don't exist. */
export const ENGINE_PAGES = ["/review", "/upload"];

/** The rules for a site whose engine is at `engineUrl` (empty: no engine). */
export function headerRules(engineUrl: string): HeaderRule[] {
  const rules: HeaderRule[] = [
    {
      source: "/:path*",
      headers: [
        { key: CSP, value: csp() },
        // browsers ignore this over plain http, so it changes nothing on localhost
        { key: "Strict-Transport-Security", value: "max-age=31536000" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      ],
    },
  ];
  if (!engineUrl) return rules;
  // The review console (reviewer only) and the upload page for pilot clients also talk to the
  // engine API, and nothing else.
  const engine = csp(`'self' ${new URL(engineUrl).origin}`);
  for (const source of ENGINE_PAGES)
    rules.push({
      source,
      headers: [
        { key: CSP, value: engine },
        { key: "X-Robots-Tag", value: "noindex" },
      ],
    });
  return rules;
}

/**
 * The same rules as a Cloudflare `_headers` file. Where two rules match one address Cloudflare
 * joins the values, and a browser obeys both of two joined policies, so a page's own rule first
 * takes the site-wide value off (`! Name`).
 */
export function cloudflareHeaders(engineUrl: string): string {
  const [site, ...pages] = headerRules(engineUrl);
  const general = new Set(site.headers.map((h) => h.key));
  const block = (path: string, lines: string[]) => [path, ...lines.map((l) => `  ${l}`)].join("\n");
  return (
    [
      block(
        "/*",
        site.headers.map((h) => `${h.key}: ${h.value}`),
      ),
      ...pages.map((p) =>
        block(
          p.source,
          p.headers.flatMap((h) => [...(general.has(h.key) ? [`! ${h.key}`] : []), `${h.key}: ${h.value}`]),
        ),
      ),
      // File names under /_next/static carry a hash of their content, so they never change.
      block("/_next/static/*", ["Cache-Control: public, max-age=31536000, immutable"]),
      // Cloudflare's own test addresses must not compete with the real one in search results.
      block("https://:worker.:account.workers.dev/*", ["X-Robots-Tag: noindex"]),
    ].join("\n\n") + "\n"
  );
}
