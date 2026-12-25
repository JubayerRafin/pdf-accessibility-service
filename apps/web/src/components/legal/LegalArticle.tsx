import type { ReactNode } from "react";

import { longDate } from "@/components/guide/GuideArticle";
import { Toc } from "@/components/guide/Toc";

/** Layout of the privacy policy and the terms: the guides' grid, with the date of the last change. */
export function LegalArticle({
  title,
  summary,
  updated,
  sections,
}: {
  title: string;
  summary: string;
  /** Date of the last change, YYYY-MM-DD. */
  updated: string;
  sections: { id: string; title: string; body: ReactNode }[];
}) {
  return (
    <article className="container-x pt-14">
      <h1 className="text-4xl font-bold sm:text-6xl">{title}</h1>
      <p className="mt-5 max-w-[60ch] text-lg leading-relaxed text-muted">{summary}</p>
      <p className="mt-4 text-sm text-muted">
        In force from <time dateTime={updated}>{longDate(updated)}</time>
      </p>
      <div className="mt-10 grid gap-10 lg:grid-cols-[14rem_1fr]">
        <aside className="lg:sticky lg:top-8 lg:self-start">
          <Toc items={sections.map((s) => ({ id: s.id, label: s.title }))} />
        </aside>
        <div className="guide-body max-w-[70ch] min-w-0 leading-relaxed text-muted">
          {sections.map((s) => (
            <section key={s.id} aria-labelledby={s.id} className="space-y-4">
              <h2 id={s.id}>{s.title}</h2>
              {s.body}
            </section>
          ))}
        </div>
      </div>
    </article>
  );
}
