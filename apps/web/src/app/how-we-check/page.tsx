import type { Metadata } from "next";

import { longDate } from "@/components/guide/GuideArticle";
import { WhatWeCheck } from "@/components/landing/WhatWeCheck";
import { ServiceOffer } from "@/components/ui/ServiceOffer";
import { SITE_URL, SHARE_IMAGE } from "@/lib/site";
import { getStats } from "@/lib/stats";

const DESCRIPTION =
  "What our free PDF checker tests, how we compared it with an independent validator, and what only a person can judge.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: "How we check PDFs",
  description: DESCRIPTION,
  alternates: { canonical: "/how-we-check" },
  openGraph: {
    images: [SHARE_IMAGE],
    type: "website",
    title: "How we check PDFs",
    description: DESCRIPTION,
    url: "/how-we-check",
  },
};

export default function HowWeCheck() {
  const s = getStats();
  return (
    <div className="container-x pt-14">
      <h1 className="text-4xl font-bold sm:text-6xl">How we check PDFs</h1>
      <div className="mt-6 max-w-[64ch] space-y-5 text-lg leading-relaxed text-muted">
        <p>
          The free checker runs {s.checks} automated checks inside your browser. Your file stays on your
          computer: the page&apos;s security settings block it from being sent anywhere.
        </p>
        <p>
          When we fix a file, we also run it through veraPDF, an independent open-source PDF validator. Then a
          person reviews it before you get it back.
        </p>
      </div>
      <WhatWeCheck />
      <section aria-labelledby="tested" className="mt-16">
        <h2 id="tested" className="text-3xl font-bold">
          How we tested the checker
        </h2>
        <p className="mt-4 max-w-[64ch] text-lg leading-relaxed text-muted">
          We ran it on {s.files} public PDFs and compared the answers with veraPDF&apos;s. On the rules both
          tools test, they agreed in {s.agreementPct}% of {s.pairs.toLocaleString("en-US")} comparisons
          (measured {longDate(s.generatedAt)}). That shows how closely the two tools agree. It doesn&apos;t
          say how accessible a file is.
        </p>
      </section>
      <ServiceOffer className="mt-16" />
    </div>
  );
}
