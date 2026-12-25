import { formatMoney } from "@/lib/pricing";
import { pricingForPage } from "@/lib/pricing-page";
import { CONTACT_EMAIL, quoteMail } from "@/lib/site";

/** The offer to do the work, for pages people reach from a search engine. */
export function ServiceOffer({ className = "" }: { className?: string }) {
  const page = pricingForPage();
  const price = page?.mode === "live" ? page.pricing : undefined;
  return (
    <section aria-labelledby="offer-title" className={`bg-signal p-6 text-text sm:p-10 ${className}`}>
      <h2 id="offer-title" className="text-2xl font-bold sm:text-3xl">
        Rather have it done for you?
      </h2>
      <p className="mt-4 max-w-[56ch] text-lg leading-relaxed">
        Send us your PDFs. We fix them, a person checks every file, and you get a report of what changed.
        {price &&
          ` It costs ${formatMoney(price.steps[0].pricePerPage, price.currency)} a page${
            price.freeFirstFilePages > 0
              ? `, and your first file is free, up to ${price.freeFirstFilePages} pages`
              : ""
          }.`}
      </p>
      <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-3">
        <a href={quoteMail()} className="btn btn-primary">
          Get a quote
        </a>
        <span>or write to {CONTACT_EMAIL}</span>
      </div>
      {price && (
        <p className="mt-4">
          <a className="font-medium underline decoration-2 underline-offset-4" href="/pricing">
            See all prices
          </a>
        </p>
      )}
    </section>
  );
}
