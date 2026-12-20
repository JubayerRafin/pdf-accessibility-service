import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Guides" };

const GUIDES = [
  {
    href: "/guides/accessible-pdf-basics",
    title: "What makes a PDF accessible",
    summary:
      "Placeholder article that shows the guide template: table of contents, sections and the embedded checker.",
  },
];

export default function Guides() {
  return (
    <div className="container-x pt-16">
      <p className="eyebrow">Guides</p>
      <h1 className="mt-3 text-4xl font-semibold">Guides</h1>
      <ul className="mt-10 grid gap-4 md:grid-cols-2">
        {GUIDES.map((g) => (
          <li key={g.href} className="card p-6">
            <h2 className="text-xl font-semibold">
              <Link href={g.href} className="underline-offset-4 hover:underline">
                {g.title}
              </Link>
            </h2>
            <p className="mt-2 text-muted">{g.summary}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
