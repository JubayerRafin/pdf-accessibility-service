/**
 * The public address of the site, used for canonical links, the sitemap and structured data.
 * Set NEXT_PUBLIC_SITE_URL (for example https://example.org, no trailing slash) when the domain is
 * known. Until then links point at localhost, which search engines ignore.
 */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000").replace(/\/+$/, "");

export const SITE_NAME = "Readable PDFs";
export const AUTHOR = "MD Jubayer Hossain";
export const CONTACT_EMAIL = "hello@readablepdfs.com";

/** Opens the visitor's own email program; the site itself sends and stores nothing. */
export const mailTo = (subject: string, lines: string[] = []) =>
  `mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent(subject)}` +
  (lines.length ? `&body=${encodeURIComponent(lines.join("\r\n"))}` : "");

/** The email for a quote, with the questions we would otherwise have to write back and ask. */
export const quoteMail = () =>
  mailTo("Quote for fixing PDFs", [
    "Hello,",
    "",
    "About how many PDFs or pages:",
    "What they are (agendas, forms, reports, scans):",
    "Where they are (attach them, or paste the web address):",
    "When you need them:",
    "",
    "Name and organization:",
  ]);

/** The email that goes with a free first file. */
export const freeFileMail = () =>
  mailTo("Free first file", [
    "Hello,",
    "",
    "Please fix the attached PDF as my free first file.",
    "",
    "Name and organization:",
  ]);

export const absolute = (path: string) => `${SITE_URL}${path.startsWith("/") ? path : `/${path}`}`;

/** The picture shown when a page is shared (scripts/make-images.mjs). Next.js doesn't pass it down to a
 *  page that has its own openGraph block, so each of those names it. */
export const SHARE_IMAGE = {
  url: "/share.png",
  width: 1200,
  height: 630,
  alt: "Readable PDFs. Can everyone read your PDF? Check it free. We fix it, and a person reviews every file.",
};
