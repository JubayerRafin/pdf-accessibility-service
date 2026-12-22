# 23. The website as plain files on Cloudflare

Date: 2026-12-23 · Status: accepted

**Context.** The domain readablepdfs.com is registered at Cloudflare, and the free checker can go live before
there is a client or an engine server. The plan was Cloudflare's Next.js preset. The site is simpler than that:
every page is static, and the checker runs in the visitor's browser. The engine's server
([deploy-hetzner.md](../deploy-hetzner.md)) can also serve the site, and that must keep working.

**Options, checked on 2026-12-23.**

| Option | For | Against |
|---|---|---|
| [vinext](https://developers.cloudflare.com/workers/framework-guides/web-apps/nextjs/) 1.4.9 | Cloudflare's default for Next.js on Workers | In beta; rebuilds the site with a second toolchain, so what is tested in CI is not what is served |
| [OpenNext](https://developers.cloudflare.com/workers/framework-guides/web-apps/opennext/) 1.21.2 | Runs the normal Next.js build | Runs a server for pages that never change, and server requests count against a daily limit |
| **Static export** on Workers static assets | No server code; requests for files are [free and unlimited](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/) | No server features; headers and 404s need care (below) |

**Decision.** `pnpm build:cloudflare` exports the site to `apps/web/out`, and `wrangler.jsonc` serves that folder.
`next build` and the Docker image are unchanged.

- **Security headers from one source.** A static export drops the headers in `next.config.ts`, among them the
  policy that stops the checker from sending a file anywhere. The rules now live in
  `src/lib/site-headers.ts`; Next.js sends them in one case and the script writes them to `out/_headers` in the
  other. Where two rules match one page Cloudflare joins the values, and a browser obeys both of two joined
  policies, so `/upload` would lose its access to the engine. Its rule takes the site-wide policy off first.
- **Hidden pages are really missing.** Next.js writes a page that calls `notFound()` as an ordinary file, which
  Cloudflare would serve with status 200. The script deletes every page that Next.js recorded as a 404, so
  Cloudflare answers 404 with the site's own page.
- **No engine, no engine pages.** With no `NEXT_PUBLIC_ENGINE_URL`, `/upload` and `/review` are a 404, like
  `/pricing` before there are prices ([ADR 20](0020-pricing-page.md)). A sign-in form that can never work is
  worse than no page, and nothing links to either.
- **Test addresses stay out of search.** Cloudflare's own `workers.dev` addresses send `noindex`.

**Consequences.** The site can't use server features (server actions, per-request pages) while it is served this
way. The engine's address is built in, so opening the upload page means a new build with
`NEXT_PUBLIC_ENGINE_URL` set and the API on its own address. CI builds this version and runs the site's browser
tests on it in Cloudflare's local runtime. That runtime is not Cloudflare's network, so the live site gets
the checks in [deploy-cloudflare.md](../deploy-cloudflare.md).
