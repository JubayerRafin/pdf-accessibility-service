import type { Metadata } from "next";

import { CONTACT_EMAIL } from "@/lib/site";

export const metadata: Metadata = { title: "Page not found" };

const LINKS: [string, string][] = [
  ["/", "Check a PDF for free"],
  ["/#fix", "Have your PDFs fixed"],
  ["/guides", "Read the guides"],
];

export default function NotFound() {
  return (
    <div className="container-x pt-14 sm:pt-20">
      <h1 className="max-w-[18ch] text-4xl font-bold sm:text-6xl">This page doesn&apos;t exist.</h1>
      <p className="mt-6 max-w-[56ch] text-lg leading-relaxed text-muted">
        The address may be mistyped, or the page may have moved. Try one of these:
      </p>
      <ul className="mt-6 space-y-3 text-lg">
        {LINKS.map(([href, label]) => (
          <li key={href}>
            <a className="link" href={href}>
              {label}
            </a>
          </li>
        ))}
      </ul>
      <p className="mt-8 text-lg text-muted">
        Still stuck? Write to{" "}
        <a className="link" href={`mailto:${CONTACT_EMAIL}`}>
          {CONTACT_EMAIL}
        </a>
        .
      </p>
    </div>
  );
}
