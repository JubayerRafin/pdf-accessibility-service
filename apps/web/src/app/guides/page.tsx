import type { Metadata } from "next";

import { GUIDES, guidePath, ldJson } from "@/lib/guides";
import { absolute, SITE_URL, SHARE_IMAGE } from "@/lib/site";

const DESCRIPTION =
  "Plain-language guides to accessible PDFs: what a PDF needs, how to check it, and what the ADA Title II rule, Section 508, WCAG, PDF/UA and the European Accessibility Act ask for.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: "PDF accessibility guides",
  description: DESCRIPTION,
  alternates: { canonical: "/guides" },
  openGraph: {
    images: [SHARE_IMAGE],
    type: "website",
    title: "PDF accessibility guides",
    description: DESCRIPTION,
    url: "/guides",
  },
};

const jsonLd = {
  "@context": "https://schema.org",
  "@type": "CollectionPage",
  name: "PDF accessibility guides",
  description: DESCRIPTION,
  url: absolute("/guides"),
  mainEntity: {
    "@type": "ItemList",
    itemListElement: GUIDES.map((g, i) => ({
      "@type": "ListItem",
      position: i + 1,
      url: absolute(guidePath(g.slug)),
      name: g.title,
    })),
  },
};

export default function Guides() {
  return (
    <div className="container-x pt-16">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: ldJson(jsonLd) }} />
      <h1 className="mt-3 text-4xl font-semibold sm:text-5xl">PDF accessibility guides</h1>
      <p className="mt-4 max-w-[62ch] text-lg text-muted">
        Plain answers for people who publish PDFs: councils, school districts, libraries, nonprofits and small
        businesses. Every guide links to the rule or standard it explains, says what tools can and can&apos;t
        check, and is not legal advice.
      </p>
      <ul className="mt-10 grid gap-4 md:grid-cols-2">
        {GUIDES.map((g) => (
          <li key={g.slug} className="card p-6">
            <h2 className="text-xl font-semibold">
              <a href={guidePath(g.slug)} className="underline-offset-4 hover:underline">
                {g.title}
              </a>
            </h2>
            <p className="mt-2 text-muted">{g.description}</p>
            <p className="mt-3 text-sm text-muted">For: {g.audience}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
