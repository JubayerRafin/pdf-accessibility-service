import type { ReactNode } from "react";

import { Toc } from "@/components/guide/Toc";

/**
 * Layout for the privacy policy and terms pages. Same grid as the guides, plus a visible
 * draft notice and the date of the last change.
 */
export function LegalArticle({
  title,
  summary,
  updated,
  toc,
  children,
}: {
  title: string;
  summary: string;
  updated: string;
  toc: { id: string; label: string }[];
  children: ReactNode;
}) {
  return (
    <article className="container-x pt-16">
      <p className="eyebrow">Legal</p>
      <h1 className="mt-3 max-w-[22ch] text-4xl font-semibold sm:text-5xl">{title}</h1>
      <p className="mt-4 max-w-[60ch] text-lg text-muted">{summary}</p>
      <p className="mt-3 font-mono text-sm text-muted">Last updated: {updated}</p>
      <div className="card mt-8 max-w-[70ch] border-warn/60 p-5 text-sm leading-relaxed text-text">
        <p>
          <strong className="text-warn">Draft for review.</strong> This page is a draft and is not legal
          advice. Parts marked &ldquo;To fill&rdquo; need details only the owner can give, and parts marked
          &ldquo;Not built yet&rdquo; describe how the fix service is planned to work once it opens.
        </p>
      </div>
      <div className="mt-10 grid gap-10 lg:grid-cols-[14rem_1fr]">
        <aside className="lg:sticky lg:top-28 lg:self-start">
          <Toc items={toc} />
        </aside>
        <div className="legal-body max-w-[70ch] space-y-5 leading-relaxed text-muted [&_a]:text-text [&_a]:underline [&_a]:underline-offset-4 [&_h2]:mt-12 [&_h2]:scroll-mt-28 [&_h2]:text-2xl [&_h2]:font-semibold [&_h2]:text-text [&_h3]:mt-8 [&_h3]:scroll-mt-28 [&_h3]:text-lg [&_h3]:font-semibold [&_h3]:text-text [&_li]:pl-1 [&_ol]:list-decimal [&_ol]:space-y-2 [&_ol]:pl-6 [&_strong]:font-semibold [&_strong]:text-text [&_ul]:list-disc [&_ul]:space-y-2 [&_ul]:pl-6">
          {children}
        </div>
      </div>
    </article>
  );
}

/** A detail only the owner can supply. Shown highlighted so it can't slip through review. */
export function Fill({ children }: { children: ReactNode }) {
  return (
    <mark className="rounded-sm border border-dashed border-warn/70 bg-warn/10 px-1 text-warn">
      [To fill: {children}]
    </mark>
  );
}

/** Marks a part that describes the fix service as planned, not as running today. */
export function Planned() {
  return (
    <span className="ml-2 inline-block rounded-full border border-line px-2 py-0.5 align-middle font-mono text-xs font-normal tracking-normal text-muted">
      Not built yet
    </span>
  );
}
