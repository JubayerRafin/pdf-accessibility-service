import type { ReactNode } from "react";

import { Checker } from "@/components/checker/Checker";
import { ServiceOffer } from "@/components/ui/ServiceOffer";
import { getGuide, guideJsonLd, guidePath, ldJson, relatedGuides } from "@/lib/guides";

import { Toc } from "./Toc";

export type Source = { title: string; publisher: string; url: string };

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/** "2026-12-20" → "December 20, 2026", the same on the server and in every browser. */
export function longDate(iso: string) {
  const [y, m, d] = iso.split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}, ${y}`;
}

export function GuideArticle({
  slug,
  toc,
  sources,
  related = [],
  children,
}: {
  slug: string;
  /** The guide's own h2 sections, in order. "Check your own PDF" and "Sources" are added here. */
  toc: { id: string; label: string }[];
  sources: Source[];
  related?: string[];
  children: ReactNode;
}) {
  const g = getGuide(slug);
  const items = [
    ...toc,
    { id: "check-your-own-pdf", label: "Check your own PDF" },
    { id: "sources", label: "Sources" },
  ];
  return (
    <article className="container-x pt-12">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: ldJson(guideJsonLd(slug)) }} />
      <nav aria-label="Breadcrumb" className="text-sm text-muted">
        <ol className="flex flex-wrap gap-x-2">
          <li>
            <a className="inline-block py-2 underline-offset-4 hover:text-text hover:underline" href="/">
              Home
            </a>
            <span aria-hidden="true" className="ml-2">
              /
            </span>
          </li>
          <li>
            <a
              className="inline-block py-2 underline-offset-4 hover:text-text hover:underline"
              href="/guides"
            >
              Guides
            </a>
          </li>
        </ol>
      </nav>
      <h1 className="mt-3 max-w-[24ch] text-4xl font-semibold sm:text-5xl">{g.title}</h1>
      <p className="mt-4 max-w-[60ch] text-lg text-muted">{g.description}</p>
      <p className="mt-4 text-sm text-muted">
        Facts and links checked against their sources on{" "}
        <time dateTime={g.checked}>{longDate(g.checked)}</time>. This guide explains rules in plain words; it
        is not legal advice.
      </p>
      <div className="mt-10 grid gap-10 lg:grid-cols-[14rem_1fr]">
        <aside className="lg:sticky lg:top-28 lg:self-start">
          <Toc items={items} />
        </aside>
        <div className="max-w-[70ch] min-w-0">
          <div className="guide-body space-y-5 leading-relaxed text-muted">
            {children}

            <h2 id="check-your-own-pdf">Check your own PDF</h2>
            <p>
              The free checker below runs 25 automated checks in your browser. Your file is read on your
              device and never uploaded. It finds common problems and explains each one in plain words, but it
              can&apos;t tell you whether a file is fully accessible: reading order, the quality of
              descriptions and meaning still need a person.
            </p>
          </div>
          <div className="mt-6">
            <Checker id="guide-check" />
          </div>
          <ServiceOffer className="mt-12" />
          <div className="guide-body mt-5 space-y-5 leading-relaxed text-muted">
            <h2 id="sources">Sources</h2>
            <ol>
              {sources.map((s) => (
                <li key={s.url}>
                  <a href={s.url}>{s.title}</a>, {s.publisher}
                </li>
              ))}
            </ol>
          </div>
        </div>
      </div>
      <nav aria-labelledby="related-heading" className="mt-16 border-t border-line/70 pt-10">
        <h2 id="related-heading" className="text-2xl font-semibold">
          More guides
        </h2>
        <ul className="mt-6 grid gap-4 md:grid-cols-3">
          {relatedGuides(slug, related).map((r) => (
            <li key={r.slug} className="card p-5">
              <a href={guidePath(r.slug)} className="font-semibold underline-offset-4 hover:underline">
                {r.short}
              </a>
              <p className="mt-2 text-sm text-muted">{r.audience}</p>
            </li>
          ))}
        </ul>
      </nav>
    </article>
  );
}
