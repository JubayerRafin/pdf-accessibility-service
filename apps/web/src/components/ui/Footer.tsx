import { ReduceMotionToggle } from "@/components/motion/ReduceMotionToggle";
import { DISCLAIMER } from "@/lib/checker/disclaimer";
import { PRICING_LIVE } from "@/lib/pricing-page";
import { CONTACT_EMAIL, SITE_NAME } from "@/lib/site";

const LINKS: [string, string][] = [
  ["/#check", "Free checker"],
  ["/#fix", "Fix my PDFs"],
  ...(PRICING_LIVE ? ([["/pricing", "Pricing"]] as [string, string][]) : []),
  ["/guides", "Guides"],
  ["/see-it-work", "Hear a PDF before and after"],
  ["/how-we-check", "How we check"],
  ["/privacy", "Privacy"],
  ["/terms", "Terms"],
];

export function Footer() {
  return (
    <footer className="on-dark mt-24 bg-text text-white">
      <div className="container-x grid gap-10 py-12 md:grid-cols-[2fr_1fr_1fr]">
        <div>
          <p className="text-xl font-bold">{SITE_NAME}</p>
          <p className="mt-4 max-w-prose text-sm leading-relaxed text-white/80">{DISCLAIMER}</p>
        </div>
        <nav aria-label="Footer">
          <ul>
            {LINKS.map(([href, label]) => (
              <li key={href}>
                <a className="inline-block py-1.5 underline-offset-4 hover:underline" href={href}>
                  {label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="space-y-5">
          <p>
            <a className="underline underline-offset-4" href={`mailto:${CONTACT_EMAIL}`}>
              {CONTACT_EMAIL}
            </a>
          </p>
          <ReduceMotionToggle />
        </div>
      </div>
    </footer>
  );
}
