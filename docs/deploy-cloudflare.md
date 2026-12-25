# Deploy the website on Cloudflare

The landing page, checker and guides as plain files on Cloudflare Workers ([ADR 23](decisions/0023-website-as-files-on-cloudflare.md)).
The engine isn't part of this; it gets its own server later ([deploy-hetzner.md](deploy-hetzner.md)). **Live since
2026-12-23** at https://readablepdfs.com, deployed from the owner's laptop. The repository isn't connected yet, so
a merge doesn't deploy by itself.

## Try it locally

```bash
cd apps/web
pnpm build:cloudflare      # writes out/
pnpm preview:cloudflare    # http://localhost:8787, in Cloudflare's own runtime
```

## Deploy from a laptop (how it is done now)

```bash
cd apps/web
pnpm exec wrangler login      # once; approve it in the browser
pnpm build:cloudflare && pnpm exec wrangler deploy
```

In Windows PowerShell write `pnpm.cmd` instead of `pnpm`.

## Deploy on every merge (optional)

`main` must contain this setup first. On the existing Worker: **Settings > Builds > Connect**, then the same
settings as below. For a new Worker:

1. [Workers & Pages](https://dash.cloudflare.com/?to=/:account/workers-and-pages) > **Create application** >
   **GitHub**, and pick this repository. Give Cloudflare access to this repository only.
2. Settings:

   | Setting | Value |
   |---|---|
   | Name | `readablepdfs` (must match `wrangler.jsonc`) |
   | Production branch | `main` |
   | Root directory | `apps/web` |
   | Build command | `pnpm build:cloudflare` |
   | Deploy command | `npx wrangler deploy` |

   No variables are needed: the site's address defaults to `https://readablepdfs.com`.
3. **Save and Deploy**, then open the `workers.dev` address it gives you and check a PDF.
4. Turn off **Settings > Build > Branch control > Enable Preview Builds**. Otherwise every branch, drafts
   included, gets a public address.

## Connect the domain (done 2026-12-23)

1. The Worker > **Settings > Domains & Routes > Add > Custom Domain** > `readablepdfs.com`. Cloudflare makes the
   DNS record and the certificate.
2. Send `www` to the main address:
   - DNS: add an `A` record, name `www`, address `192.0.2.1`, **Proxied**. (The address is a placeholder; the
     redirect answers before it is used.)
   - **Rules > Redirect Rules**: request URL `http*://www.readablepdfs.com/*`, target
     `https://readablepdfs.com/${2}`, status 301, keep the query string.
3. Turn on **SSL/TLS > Edge Certificates > Always Use HTTPS**.
4. Turn Web Analytics off for the domain. Cloudflare adds its script to new domains by itself; the security
   policy blocked it, but every visitor's browser logged an error. (`PATCH /zones/{id}/settings/rum` with
   `off`, even if it already reads `off`.)
5. Check that **Email Address Obfuscation** (under Security or Scrape Shield) is off. It rewrites the email links
   in the pages and adds a script of its own.
6. **Email:** `hello@readablepdfs.com` is a Zoho Mail mailbox (free plan: webmail and phone app only). Keep
   Cloudflare's Email Routing off, because it replaces the MX records. DNS holds Zoho's MX records, one SPF
   record, Zoho's DKIM key and a DMARC record. Copy the exact values from Zoho's admin console. The privacy
   policy names the mailbox provider, so change it before moving the mailbox.

## Check the live site

```bash
curl -sI https://readablepdfs.com/ | grep -i content-security-policy    # connect-src 'self'
curl -sI https://readablepdfs.com/upload | head -1                      # 404 until there is an engine
curl -sI https://www.readablepdfs.com/guides | grep -i location         # https://readablepdfs.com/guides
cd apps/web && CLOUDFLARE=1 BASE_URL=https://readablepdfs.com pnpm test:e2e e2e/cloudflare.spec.ts e2e/site.spec.ts
```

Leave Cloudflare's Web Analytics, Rocket Loader and email address obfuscation off: they add scripts to the
page, and the site's security policy only allows its own connections.

## Every day

- **Update:** run the laptop deploy above (or merge to `main`, once the repository is connected).
- **Undo:** the Worker > **Deployments**, and roll back to an earlier version.

## When the engine has a server

1. Put the API on `api.readablepdfs.com` ([deploy-hetzner.md](deploy-hetzner.md#the-website-on-cloudflare-instead)).
2. In **Settings > Build > Build variables and secrets**, set `NEXT_PUBLIC_ENGINE_URL=https://api.readablepdfs.com`
   and build again. `/upload` and `/review` then exist, and only they may connect to the engine.
3. The test "pages that aren't open yet" in `e2e/cloudflare.spec.ts` describes a site with no engine; run
   `e2e/site.spec.ts` only against the live site from then on.
