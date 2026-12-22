import type { Metadata } from "next";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { Estimator } from "@/components/pricing/Estimator";
import { formatMoney, formatPages, type Pricing } from "@/lib/pricing";
import { pricingForPage } from "@/lib/pricing-page";
import { SITE_URL } from "@/lib/site";

// Decided at build time from src/content/pricing.ts: the page is a 404 until the owner sets
// every price and `publish: true` (or PRICING_PREVIEW=1 for a preview). See ADR 20.
export const dynamic = "force-static";

const DESCRIPTION =
  "Per-page prices for fixing PDFs for screen readers. Software does the repetitive work and a person checks every file before you download it.";

export function generateMetadata(): Metadata {
  const page = pricingForPage();
  if (!page) return {};
  const base: Metadata = { metadataBase: new URL(SITE_URL), title: "Pricing", description: DESCRIPTION };
  if (page.mode !== "live") return { ...base, robots: { index: false, follow: false } };
  return {
    ...base,
    alternates: { canonical: "/pricing" },
    openGraph: { type: "website", title: "Pricing", description: DESCRIPTION, url: "/pricing" },
  };
}

const INCLUDED: [string, string][] = [
  ["Tags and reading order", "Headings, lists, paragraphs and the order a screen reader follows."],
  ["Tables", "Header cells marked, so each value is read with its row and column."],
  ["Picture descriptions", "Written or checked by a person, not left to software alone."],
  ["Scanned pages", "Text read from the image, so a screen reader has words to read."],
  ["Form fields", "Names a screen reader can announce, in a sensible tab order."],
  ["Checked by veraPDF", "Every fixed file is run through the open-source PDF/UA validator."],
  ["Nothing on the page moves", "Tags are added around your content; the printed page looks the same."],
  ["A report per file", "What was fixed, and anything that still needs you, in plain words."],
];

function stepRange(s: Pricing["steps"][number]): string {
  return s.upToPages === null
    ? `Page ${s.fromPage.toLocaleString("en-US")} onwards`
    : `Pages ${s.fromPage.toLocaleString("en-US")} to ${s.upToPages.toLocaleString("en-US")}`;
}

function Banner({ mode }: { mode: "preview" | "example" }) {
  return (
    <div className="container-x pt-6">
      <p className="rounded-[6px] border border-warn/60 bg-warn/10 px-4 py-3 text-sm text-text">
        <strong className="font-semibold">
          {mode === "example" ? "Example prices, not real ones." : "Preview."}
        </strong>{" "}
        {mode === "example"
          ? "The owner has not set prices yet. This page is hidden on the live site until they are set."
          : "These are your prices. The page stays hidden until you set publish: true in src/content/pricing.ts."}
      </p>
    </div>
  );
}

export default function PricingPage() {
  const page = pricingForPage();
  if (!page) notFound();
  const { mode, pricing: p } = page;
  const fmt = (n: number) => formatMoney(n, p.currency);
  const mail = (subject: string) => `mailto:${p.contactEmail}?subject=${encodeURIComponent(subject)}`;
  const facts: [string, string][] = [
    ["Ready", p.turnaround],
    ["Minimum order", p.minimumOrder > 0 ? fmt(p.minimumOrder) : "none"],
    ["Scanned pages", p.extraPerPage.scanned > 0 ? `+${fmt(p.extraPerPage.scanned)} a page` : "no extra"],
    [
      "Pages with form fields",
      p.extraPerPage.forms > 0 ? `+${fmt(p.extraPerPage.forms)} a page` : "no extra",
    ],
  ];

  return (
    <>
      {mode !== "live" && <Banner mode={mode} />}
      <section className="relative overflow-hidden" aria-labelledby="pricing-title">
        <div className="container-x relative pt-14 pb-4 sm:pt-20">
          <h1
            id="pricing-title"
            className="mt-4 max-w-[18ch] text-[clamp(2.2rem,6vw,4rem)] leading-[1.04] font-semibold"
          >
            Pay per page. A person checks every file.
          </h1>
          <p className="mt-5 max-w-[58ch] text-lg leading-relaxed text-muted">
            Software does the repetitive tagging in seconds. A reviewer then reads each fixed file the way a
            screen reader will and approves it before you get it back. Files are ready {p.turnaround}.
          </p>
        </div>
      </section>

      <section aria-labelledby="steps-title" className="container-x mt-10">
        <h2 id="steps-title" className="sr-only">
          Price per page
        </h2>
        <ol className="grid gap-3 md:grid-flow-col md:auto-cols-fr">
          {p.steps.map((s, i) => (
            <li
              key={s.fromPage}
              className="price-card rise card relative overflow-hidden p-6 sm:p-7"
              style={{ animationDelay: `${80 + i * 90}ms` }}
            >
              <h3 className="text-sm text-accent">{s.name}</h3>
              <p className="mt-4 text-5xl font-semibold">
                {fmt(s.pricePerPage)}
                <span className="ml-2 font-sans text-base font-normal text-muted">a page</span>
              </p>
              <p className="mt-3 text-muted">{stepRange(s)}</p>
              {s.note && <p className="mt-2 text-sm text-muted">{s.note}</p>}
            </li>
          ))}
        </ol>
        {p.steps.length > 1 && (
          <p className="mt-4 max-w-[70ch] text-sm text-muted">
            Pages are priced in steps, so a bigger order never costs more per page: the first{" "}
            {formatPages(p.steps[0].upToPages ?? 0)} of an order at {fmt(p.steps[0].pricePerPage)} each, the
            pages after that at the next step&apos;s price.
          </p>
        )}
        <dl className="rise mt-8 grid grid-cols-2 gap-px overflow-hidden rounded-[6px] border border-line bg-line text-sm lg:grid-cols-4">
          {facts.map(([k, v]) => (
            <div key={k} className="bg-surface p-4">
              <dt className="text-xs text-muted uppercase">{k}</dt>
              <dd className="mt-1 text-base">{v}</dd>
            </div>
          ))}
        </dl>
        {p.freeFirstFilePages > 0 && (
          <div className="rise card mt-3 flex flex-col gap-4 border-accent/40 p-6 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-lg">
              <span className="font-semibold">Your first file is free</span>
              <span className="text-muted">, up to {formatPages(p.freeFirstFilePages)}.</span> See the result
              before you pay for anything.
            </p>
            <a className="btn btn-ghost shrink-0" href={mail("Free first file")}>
              Ask for your free file
            </a>
          </div>
        )}
      </section>

      <section aria-labelledby="estimate-title" className="container-x mt-24">
        <h2 id="estimate-title" className="mt-3 text-3xl font-semibold sm:text-4xl">
          What would my order cost?
        </h2>
        <div className="mt-8">
          <Estimator pricing={p} />
        </div>
      </section>

      <section aria-labelledby="included-title" className="container-x mt-24">
        <h2 id="included-title" className="mt-3 max-w-[24ch] text-3xl font-semibold sm:text-4xl">
          What each file gets
        </h2>
        <ul className="mt-10 grid gap-x-10 gap-y-6 sm:grid-cols-2 lg:grid-cols-4">
          {INCLUDED.map(([title, text]) => (
            <li key={title} className="border-t border-line pt-4">
              <h3 className="font-semibold">{title}</h3>
              <p className="mt-2 text-sm text-muted">{text}</p>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="faq-title" className="container-x mt-24">
        <h2 id="faq-title" className="mt-3 text-3xl font-semibold sm:text-4xl">
          Before you ask
        </h2>
        <div className="mt-8 divide-y divide-line border-y border-line">
          <Faq q="What counts as a page?">
            Every page of the PDF, as your PDF reader numbers them. A ten-page agenda is ten pages.
          </Faq>
          <Faq q="Can you promise my files meet the law?">
            No one can honestly promise that from automated checks alone. Each file&apos;s report shows which
            checks it passes and anything that still fails, and a person has read the file before you get it.
            Whether your website meets a rule such as ADA Title II depends on more than PDFs; ask your
            attorney about your case.
          </Faq>
          <Faq q="What if part of a file can't be fixed?">
            The file&apos;s report says what still needs work and why, for example a chart whose meaning only
            you know. Nothing is hidden behind a score.
          </Faq>
          <Faq q="Do I need to sign up?">
            No. Email us your PDFs, or the address of the web page they are on. We&apos;ll reply with a price
            before any work starts.
          </Faq>
          <Faq q="When and how do I pay?">
            After you have your fixed files. We send an invoice in {p.currency}, due within 14 days, and agree
            the payment method with you in the quote.
          </Faq>
          <Faq q="What if I find a problem afterwards?">
            Tell us within 30 days. We fix it again at no charge, or you don&apos;t pay for that file.
          </Faq>
          <Faq q="What happens to my files?">
            They are used only to do your job, then deleted. The <a href="/privacy">privacy policy</a> says
            when.
          </Faq>
          <Faq q="Can I check my files first?">
            Yes. The <a href="/#check">free checker</a> runs in your browser and never uploads the file.
          </Faq>
        </div>
      </section>

      <section aria-labelledby="ask-title" className="container-x mt-24">
        <div className="card relative grid gap-6 overflow-hidden p-6 sm:p-10 md:grid-cols-[1.4fr_1fr] md:items-center">
          <div>
            <h2 id="ask-title" className="text-3xl font-semibold">
              Have a lot of PDFs?
            </h2>
            <p className="mt-3 max-w-[52ch] text-muted">
              {p.quoteAbovePages > 0
                ? `For more than ${formatPages(p.quoteAbovePages)} in one order, or a yearly plan, we'll send a quote.`
                : "For a yearly plan or a whole website's PDFs, we'll send a quote."}
            </p>
          </div>
          <div className="flex flex-wrap gap-3 md:justify-end">
            <a className="btn btn-primary" href={mail("Quote for fixing PDFs")}>
              Ask for a quote
            </a>
            <a className="btn btn-ghost" href="/#check">
              Try the free checker
            </a>
          </div>
        </div>
      </section>
    </>
  );
}

function Faq({ q, children }: { q: string; children: ReactNode }) {
  return (
    <details className="faq group py-1">
      <summary className="flex min-h-12 cursor-pointer list-none items-center justify-between gap-4 py-3 text-lg font-medium">
        {q}
        <span aria-hidden="true" className="text-accent transition-transform group-open:rotate-45">
          +
        </span>
      </summary>
      <p className="max-w-[70ch] pb-5 text-muted [&_a]:text-text [&_a]:underline [&_a]:decoration-accent [&_a]:underline-offset-4">
        {children}
      </p>
    </details>
  );
}
