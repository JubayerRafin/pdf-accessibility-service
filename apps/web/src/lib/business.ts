import { PRICING } from "@/content/pricing";

import { PRICING_LIVE } from "./pricing-page";
import { absolute, AUTHOR, CONTACT_EMAIL, SITE_NAME } from "./site";

/** schema.org data for the home page: the site's name for search results, and what is sold. */
export function businessJsonLd() {
  const provider = {
    "@type": "Organization",
    "@id": absolute("/#business"),
    name: SITE_NAME,
    url: absolute("/"),
    email: CONTACT_EMAIL,
    logo: absolute("/apple-icon.png"),
    founder: { "@type": "Person", name: AUTHOR },
  };
  return [
    { "@context": "https://schema.org", "@type": "WebSite", name: SITE_NAME, url: absolute("/") },
    { "@context": "https://schema.org", ...provider },
    {
      "@context": "https://schema.org",
      "@type": "Service",
      name: "PDF accessibility fixing",
      serviceType: "PDF remediation",
      description:
        "PDFs fixed for screen readers: tags, reading order, tables, form fields, picture descriptions and scanned text. A person reviews every file.",
      provider: { "@id": provider["@id"] },
      ...(PRICING_LIVE && PRICING.steps[0].pricePerPage !== null
        ? {
            offers: {
              "@type": "Offer",
              url: absolute("/pricing"),
              priceSpecification: {
                "@type": "UnitPriceSpecification",
                price: PRICING.steps[0].pricePerPage,
                priceCurrency: PRICING.currency,
                unitText: "page",
              },
            },
          }
        : {}),
    },
  ];
}
