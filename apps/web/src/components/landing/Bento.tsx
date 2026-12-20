import type { SiteStats } from "@/lib/stats";

export function Bento({ stats }: { stats: SiteStats }) {
  return (
    <section aria-labelledby="numbers" className="container-x mt-28">
      <p className="eyebrow">Measured, not promised</p>
      <h2 id="numbers" className="mt-3 max-w-[22ch] text-3xl font-semibold sm:text-4xl">
        The checker is tested against the industry validator.
      </h2>
      <div className="mt-10 grid auto-rows-[minmax(9rem,auto)] gap-3 sm:grid-cols-2 lg:grid-cols-6">
        <div className="card relative overflow-hidden p-6 sm:col-span-2 lg:col-span-3 lg:row-span-2">
          <p className="font-mono text-6xl font-semibold tabular-nums sm:text-7xl">
            {stats.agreementPct}
            <span className="text-3xl text-muted">%</span>
          </p>
          <p className="mt-4 max-w-[40ch] text-muted">
            agreement with veraPDF on the rules both tools test: {stats.pairs.toLocaleString("en-US")}{" "}
            file-rule pairs across {stats.files} public PDFs from the CC0 PDF Accessibility Benchmark.
          </p>
          <p className="mt-6 font-mono text-xs text-muted">
            veraPDF 1.30.4, PDF/UA-1 profile · measured {stats.generatedAt}
          </p>
        </div>
        <div className="card p-6 lg:col-span-3">
          <p className="font-mono text-5xl font-semibold">{stats.checks}</p>
          <p className="mt-3 text-muted">
            checks, from tags and reading order to fonts, links and form fields
          </p>
        </div>
        <div className="card p-6 lg:col-span-2">
          <p className="font-mono text-5xl font-semibold">0</p>
          <p className="mt-3 text-muted">
            bytes uploaded. The page&apos;s security policy blocks sending files anywhere.
          </p>
        </div>
        <div className="card p-6 lg:col-span-1">
          <p className="font-mono text-4xl font-semibold tabular-nums">{stats.medianMs}</p>
          <p className="mt-3 text-sm text-muted">ms median per file (Node, 4 CPU cores)</p>
        </div>
        <div className="card p-6 sm:col-span-2 lg:col-span-6">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-baseline sm:gap-6">
            <p className="font-mono text-3xl font-semibold whitespace-nowrap">Apr 26, 2027</p>
            <p className="text-muted">
              US state and local governments serving 50,000 or more people must meet WCAG 2.1 AA for web
              content, PDFs included, under the ADA Title II rule. Smaller ones follow on April 26, 2028.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
