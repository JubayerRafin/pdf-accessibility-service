/**
 * The public address of the site, used for canonical links, the sitemap and structured data.
 * Set NEXT_PUBLIC_SITE_URL (for example https://example.org, no trailing slash) when the domain is
 * known. Until then links point at localhost, which search engines ignore.
 */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000").replace(/\/+$/, "");

export const SITE_NAME = "PDF accessibility checker";
export const AUTHOR = "MD Jubayer Hossain";

export const absolute = (path: string) => `${SITE_URL}${path.startsWith("/") ? path : `/${path}`}`;
