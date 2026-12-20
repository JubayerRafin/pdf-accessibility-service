import type { ReactNode } from "react";

import { Toc } from "./Toc";

export function GuideArticle({
  title,
  summary,
  toc,
  children,
}: {
  title: string;
  summary: string;
  toc: { id: string; label: string }[];
  children: ReactNode;
}) {
  return (
    <article className="container-x pt-16">
      <p className="eyebrow">Guide</p>
      <h1 className="mt-3 max-w-[22ch] text-4xl font-semibold sm:text-5xl">{title}</h1>
      <p className="mt-4 max-w-[60ch] text-lg text-muted">{summary}</p>
      <div className="mt-10 grid gap-10 lg:grid-cols-[14rem_1fr]">
        <aside className="lg:sticky lg:top-28 lg:self-start">
          <Toc items={toc} />
        </aside>
        <div className="guide-body max-w-[70ch] space-y-5 leading-relaxed text-muted [&_h2]:mt-12 [&_h2]:scroll-mt-28 [&_h2]:text-2xl [&_h2]:font-semibold [&_h2]:text-text">
          {children}
        </div>
      </div>
    </article>
  );
}
