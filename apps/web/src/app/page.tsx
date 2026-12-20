import { Checker } from "@/components/checker/Checker";
import { Bento } from "@/components/landing/Bento";
import { Hero } from "@/components/landing/Hero";
import { TagScene } from "@/components/landing/TagScene";
import { WhatWeCheck } from "@/components/landing/WhatWeCheck";
import { getStats } from "@/lib/stats";

export default function Home() {
  const stats = getStats();
  return (
    <>
      <Hero />
      <section aria-labelledby="check-title" className="container-x mt-6">
        <div className="grid gap-8 lg:grid-cols-[1fr_2fr]">
          <div>
            <p className="eyebrow">Checker</p>
            <h2 id="check-title" className="mt-3 text-3xl font-semibold">
              Check a PDF
            </h2>
            <p className="mt-4 max-w-[38ch] text-muted">
              Results come with why each problem matters and how it can be fixed. You can save them as a
              report to share.
            </p>
            <p className="mt-4 max-w-[38ch] text-sm text-muted">
              Automated checks find common problems. A person still needs to check reading order, picture
              descriptions and contrast.
            </p>
          </div>
          <Checker />
        </div>
      </section>
      <TagScene />
      <Bento stats={stats} />
      <WhatWeCheck />
      <section aria-labelledby="fix" className="container-x mt-28">
        <div className="card grid gap-6 p-6 sm:p-10 md:grid-cols-[1.2fr_1fr] md:items-center">
          <div>
            <p className="eyebrow">Coming next</p>
            <h2 id="fix" className="mt-3 text-3xl font-semibold">
              Fixing, with a person in the loop
            </h2>
            <p className="mt-4 max-w-[52ch] text-muted">
              The fix service tags PDFs for screen readers: titles, language, headings, reading order, tables
              and picture descriptions. Software does the repetitive work, and a person reviews every fixed
              file before it is delivered.
            </p>
          </div>
          <ul className="space-y-3 text-sm text-muted">
            <li className="flex gap-3">
              <span className="font-mono text-accent">✓</span> Document settings fixes run today
            </li>
            <li className="flex gap-3">
              <span className="font-mono text-accent">✓</span> veraPDF validates every output
            </li>
            <li className="flex gap-3">
              <span className="font-mono text-muted">○</span> Layout detection and tagging (in progress)
            </li>
          </ul>
        </div>
      </section>
    </>
  );
}
