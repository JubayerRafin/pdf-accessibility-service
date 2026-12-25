import { PRICING_LIVE } from "@/lib/pricing-page";
import { SITE_NAME } from "@/lib/site";

const LINKS: [string, string][] = [
  ["/#fix", "Fix my PDFs"],
  ["/see-it-work", "See it work"],
  ["/guides", "Guides"],
  ...(PRICING_LIVE ? ([["/pricing", "Pricing"]] as [string, string][]) : []),
  ["/#contact", "Contact"],
];

export function Header() {
  return (
    <header className="bg-signal text-text">
      <div className="container-x flex min-h-16 flex-wrap items-center justify-between gap-x-8 py-2">
        <a href="/" className="inline-block py-2 text-2xl font-bold tracking-tight">
          {SITE_NAME}
        </a>
        <nav aria-label="Main">
          <ul className="flex flex-wrap gap-x-6">
            {LINKS.map(([href, label]) => (
              <li key={href}>
                <a
                  className="inline-block py-2.5 font-medium decoration-2 underline-offset-4 hover:underline"
                  href={href}
                >
                  {label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </div>
    </header>
  );
}
