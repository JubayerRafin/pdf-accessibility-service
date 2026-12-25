import type { Metadata } from "next";

import { absolute, AUTHOR, SITE_NAME, SITE_URL, SHARE_IMAGE } from "./site";

export type Guide = {
  slug: string;
  /** Page heading and the <title>. */
  title: string;
  /** Meta description and the line under the heading: one or two plain sentences. */
  description: string;
  /** Short label for cards and related links. */
  short: string;
  /** Who the guide is mainly for, shown on the guides page. */
  audience: string;
  published: string;
  /** The day every fact and link in the guide was last checked against its source. */
  checked: string;
};

/**
 * The ten guides, in the order the guides page lists them. Topics and research notes:
 * docs/decisions/0013-guides.md. Each slug must have src/app/guides/<slug>/page.mdx (a test checks).
 */
export const GUIDES: Guide[] = [
  {
    slug: "accessible-pdf-basics",
    title: "What makes a PDF accessible: a plain checklist",
    short: "What makes a PDF accessible",
    description:
      "The ten things a PDF needs so people using screen readers, magnifiers and keyboards can read it, and which of them a tool can check for you.",
    audience: "Anyone who publishes PDFs",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "ada-title-ii-pdf-rules",
    title: "The ADA Title II web rule and your PDFs",
    short: "ADA Title II and PDFs",
    description:
      "What the U.S. Justice Department's rule asks of state and local government PDFs, the deadlines in April 2027 and April 2028, and how to work out which one is yours.",
    audience: "Cities, counties, school districts, libraries and special districts",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "ada-title-ii-old-pdfs",
    title: "Old PDFs and the ADA Title II exceptions",
    short: "Old PDFs and the exceptions",
    description:
      "When a PDF posted before your deadline can stay as it is, when it can't, and how to sort a large archive without fixing every file.",
    audience: "Public bodies with years of agendas, minutes and reports online",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "pdf-accessibility-standards",
    title: "WCAG, PDF/UA, Section 508 and the EAA: which rules apply to your PDFs",
    short: "Which rules apply to your PDFs",
    description:
      "A plain map of the standards and laws that mention PDFs: what each one is, who it covers and how they fit together.",
    audience: "Organizations working out what they must meet",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "check-pdf-accessibility",
    title: "How to check a PDF for accessibility, and what tools can't tell you",
    short: "How to check a PDF",
    description:
      "A step-by-step check you can do in about fifteen minutes with free tools, and the parts that always need a person.",
    audience: "Staff who publish PDFs and need to check them",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "accessible-pdf-from-word",
    title: "How to make an accessible PDF from Word",
    short: "Accessible PDFs from Word",
    description:
      "Most accessibility problems are cheaper to fix in the Word file than in the PDF. Here is what to set up in Word and the one save setting that keeps it.",
    audience: "Anyone who writes documents in Microsoft Word",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "pdf-alt-text",
    title: "Alt text for pictures and charts in PDFs",
    short: "Alt text in PDFs",
    description:
      "How to write a short description for a photo, a logo, a chart or a map, when to mark a picture as decoration, and where long descriptions go.",
    audience: "Writers and designers",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "accessible-pdf-tables",
    title: "Accessible tables in PDFs",
    short: "Accessible tables",
    description:
      "Why screen readers get lost in PDF tables, how header cells fix it, and how to keep tables simple enough to tag well.",
    audience: "Anyone who publishes budgets, schedules or data in PDFs",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "scanned-pdf-accessibility",
    title: "Scanned PDFs: why they fail and what OCR does and doesn't fix",
    short: "Scanned PDFs and OCR",
    description:
      "A scan is a picture of a page. Here is how to tell if a PDF is scanned, what text recognition adds, and why it isn't the last step.",
    audience: "Offices that scan signed letters, old records and handouts",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
  {
    slug: "accessible-pdf-forms",
    title: "Accessible PDF forms",
    short: "Accessible PDF forms",
    description:
      "What a fillable form needs so people can complete it with a keyboard or a screen reader, and when an online form is the better choice.",
    audience: "Anyone who publishes application, registration or request forms",
    published: "2026-12-20",
    checked: "2026-12-20",
  },
];

export function getGuide(slug: string): Guide {
  const g = GUIDES.find((x) => x.slug === slug);
  if (!g) throw new Error(`Unknown guide: ${slug}`);
  return g;
}

export const guidePath = (slug: string) => `/guides/${slug}`;

/** Metadata for a guide page: title, description, canonical link and Open Graph. */
export function guideMetadata(slug: string): Metadata {
  const g = getGuide(slug);
  const path = guidePath(slug);
  return {
    metadataBase: new URL(SITE_URL),
    title: g.title,
    description: g.description,
    alternates: { canonical: path },
    authors: [{ name: AUTHOR }],
    openGraph: {
      images: [SHARE_IMAGE],
      type: "article",
      title: g.title,
      description: g.description,
      url: path,
      siteName: SITE_NAME,
      locale: "en_US",
      publishedTime: g.published,
      modifiedTime: g.checked,
      authors: [AUTHOR],
    },
    twitter: { card: "summary_large_image", title: g.title, description: g.description },
  };
}

/** schema.org Article and BreadcrumbList for a guide. */
export function guideJsonLd(slug: string) {
  const g = getGuide(slug);
  const url = absolute(guidePath(slug));
  return [
    {
      "@context": "https://schema.org",
      "@type": "Article",
      headline: g.title,
      description: g.description,
      datePublished: g.published,
      dateModified: g.checked,
      inLanguage: "en",
      url,
      mainEntityOfPage: url,
      author: { "@type": "Person", name: AUTHOR },
      publisher: { "@type": "Person", name: AUTHOR },
    },
    {
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      itemListElement: [
        { "@type": "ListItem", position: 1, name: "Home", item: absolute("/") },
        { "@type": "ListItem", position: 2, name: "Guides", item: absolute("/guides") },
        { "@type": "ListItem", position: 3, name: g.title, item: url },
      ],
    },
  ];
}

/** JSON for a <script type="application/ld+json">, with "<" escaped so text can't close the tag. */
export const ldJson = (data: unknown) => JSON.stringify(data).replace(/</g, "\\u003c");

/** Other guides to suggest at the end of a guide: the named ones first, then the next in order. */
export function relatedGuides(slug: string, prefer: string[] = [], count = 3): Guide[] {
  const out: Guide[] = [];
  for (const s of prefer) if (s !== slug && !out.some((g) => g.slug === s)) out.push(getGuide(s));
  const start = GUIDES.findIndex((g) => g.slug === slug);
  for (let i = 1; out.length < count && i < GUIDES.length; i++) {
    const g = GUIDES[(start + i) % GUIDES.length];
    if (g.slug !== slug && !out.includes(g)) out.push(g);
  }
  return out.slice(0, count);
}
