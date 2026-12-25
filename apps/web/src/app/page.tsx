import type { Metadata } from "next";

import { Checker } from "@/components/checker/Checker";
import { businessJsonLd } from "@/lib/business";
import { ldJson } from "@/lib/guides";
import { formatMoney } from "@/lib/pricing";
import { PRICING_LIVE, pricingForPage } from "@/lib/pricing-page";
import { AUTHOR, CONTACT_EMAIL, quoteMail, SITE_NAME, SITE_URL, SHARE_IMAGE } from "@/lib/site";

const TITLE = `Free PDF accessibility checker and PDF fixing · ${SITE_NAME}`;
const DESCRIPTION =
  "Check a PDF for common screen reader problems, free and without uploading it. If it needs work, we can fix the file for you, and a person reviews the result.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { absolute: TITLE },
  description: DESCRIPTION,
  alternates: { canonical: "/" },
  openGraph: {
    images: [SHARE_IMAGE],
    type: "website",
    siteName: SITE_NAME,
    title: TITLE,
    description: DESCRIPTION,
    url: "/",
  },
};

const STEPS: [string, string][] = [
  ["You send", "Your PDFs, or the address of the web page they are on."],
  ["We fix", "Headings, reading order, tables, form fields, picture descriptions and scanned text."],
  ["We check", "Automated checks look for problems, then a person reviews every file."],
  [
    "You get",
    "A PDF that looks the same on the page, and a report of what changed and what still needs you.",
  ],
];

export default function Home() {
  const price = PRICING_LIVE ? pricingForPage()?.pricing : undefined;
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: ldJson(businessJsonLd()) }} />
      <section aria-labelledby="check-title">
        <div className="bg-signal pt-10 pb-28 sm:pt-16 sm:pb-32">
          <div className="container-x">
            <h1
              id="check-title"
              className="max-w-[17ch] text-[clamp(2.6rem,7.2vw,5.25rem)] leading-[1] font-bold tracking-[-0.035em]"
            >
              Can everyone read your PDF? Find out now.
            </h1>
            <p className="mt-6 max-w-[46ch] text-lg leading-relaxed sm:text-xl">
              Check it here for free. If a screen reader would struggle with it, we can fix the file
              {price && ` for ${formatMoney(price.steps[0].pricePerPage, price.currency)} a page`}.
            </p>
          </div>
        </div>
        <div className="container-x -mt-20">
          <Checker headingLevel={2} />
        </div>
      </section>

      <section id="fix" aria-labelledby="fix-title" className="container-x mt-20 scroll-mt-8 sm:mt-28">
        <div className="grid gap-10 lg:grid-cols-2 lg:gap-16">
          <div>
            <h2 id="fix-title" className="text-4xl font-bold sm:text-5xl">
              Found problems? We can fix the file for you.
            </h2>
            <p className="mt-5 max-w-[50ch] text-lg leading-relaxed text-muted">
              Agendas, forms, reports, newsletters: send us what you publish. You don&apos;t need new software
              or training, and a person checks every file before you get it back.
            </p>
            {price && (
              <p className="mt-5 max-w-[50ch] text-lg">
                <strong>{formatMoney(price.steps[0].pricePerPage, price.currency)} a page.</strong>{" "}
                {price.freeFirstFilePages > 0 &&
                  `Your first file is free, up to ${price.freeFirstFilePages} pages. `}
                <a className="link" href="/pricing">
                  See all prices
                </a>
              </p>
            )}
            <div className="mt-7 flex flex-wrap items-center gap-x-5 gap-y-3">
              <a href={quoteMail()} className="btn btn-primary">
                Get a quote
              </a>
              <span className="text-muted">or write to {CONTACT_EMAIL}</span>
            </div>
          </div>
          <div className="self-start">
            <figure className="border-2 border-text">
              <figcaption className="border-b-2 border-text px-5 py-3 font-bold">
                What a screen reader might say
              </figcaption>
              <dl>
                <div className="px-5 py-5">
                  <dt className="font-bold text-fail">Before</dt>
                  <dd className="mt-1 text-lg">&ldquo;Graphic. Graphic. Blank.&rdquo;</dd>
                </div>
                <div className="border-t-2 border-text bg-signal px-5 py-5">
                  <dt className="font-bold">After</dt>
                  <dd className="mt-1 text-lg">
                    &ldquo;Heading 1, Town council agenda. Table, 3 columns, 8 rows.&rdquo;
                  </dd>
                </div>
              </dl>
            </figure>
            <p className="mt-4">
              <a className="link" href="/see-it-work">
                Hear a real PDF before and after
              </a>
            </p>
          </div>
        </div>
      </section>

      <section aria-labelledby="how-title" className="container-x mt-20 sm:mt-28">
        <h2 id="how-title" className="text-3xl font-bold sm:text-4xl">
          How it works
        </h2>
        <ol className="mt-6 border-b-2 border-text">
          {STEPS.map(([k, v]) => (
            <li key={k} className="grid gap-1 border-t-2 border-text py-5 sm:grid-cols-[12rem_1fr]">
              <h3 className="text-xl font-bold">{k}</h3>
              <p className="max-w-[60ch] text-lg text-muted">{v}</p>
            </li>
          ))}
        </ol>
        <p className="mt-5">
          <a className="link" href="/how-we-check">
            What we test, and what only a person can judge
          </a>
        </p>
      </section>

      <section aria-labelledby="deadline-title" className="mt-20 bg-surface-2 py-14 sm:mt-28 sm:py-20">
        <div className="container-x grid gap-6 lg:grid-cols-2 lg:gap-16">
          <h2 id="deadline-title" className="text-3xl font-bold sm:text-4xl">
            US public bodies have until April 26, 2027.
          </h2>
          <div className="text-lg leading-relaxed">
            <p className="max-w-[56ch]">
              State and local governments serving 50,000 or more people must meet WCAG 2.1 AA for web content,
              PDFs included, under the ADA Title II rule. Smaller ones follow on April 26, 2028.
            </p>
            <p className="mt-4">
              <a className="link" href="/guides/ada-title-ii-pdf-rules">
                Read the rules in plain words
              </a>
            </p>
          </div>
        </div>
      </section>

      <section
        id="contact"
        aria-labelledby="contact-title"
        className="container-x mt-20 scroll-mt-8 sm:mt-28"
      >
        <h2 id="contact-title" className="text-3xl font-bold sm:text-4xl">
          Talk to the person who does the work
        </h2>
        <p className="mt-5 max-w-[60ch] text-lg leading-relaxed text-muted">
          {SITE_NAME} is run by {AUTHOR}. Tell us roughly how many PDFs you have and what kind they are, and
          you&apos;ll get a price before any work starts.
        </p>
        <p className="mt-5 text-xl font-bold sm:text-2xl">
          <a className="link break-words" href={`mailto:${CONTACT_EMAIL}`}>
            {CONTACT_EMAIL}
          </a>
        </p>
      </section>
    </>
  );
}
