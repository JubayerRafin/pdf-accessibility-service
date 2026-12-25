import { CHECK_IDS, COPY } from "@/lib/checker/copy";
import type { Group } from "@/lib/checker/types";

const GROUPS: [Group, string][] = [
  ["basics", "Basics"],
  ["structure", "Structure"],
  ["content", "Content"],
  ["navigation", "Navigation"],
  ["forms", "Forms"],
];

export function WhatWeCheck() {
  return (
    <>
      <section aria-labelledby="what" className="mt-16">
        <h2 id="what" className="text-3xl font-bold">
          What the checker looks at
        </h2>
        <div className="mt-8 grid gap-x-12 gap-y-10 sm:grid-cols-2 lg:grid-cols-3">
          {GROUPS.map(([g, title]) => (
            <div key={g}>
              <h3 className="border-b-2 border-text pb-2 text-lg font-bold">{title}</h3>
              <ul className="mt-3 space-y-2 text-muted">
                {CHECK_IDS.filter((id) => COPY[id].group === g).map((id) => (
                  <li key={id}>{COPY[id].label}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
      <section aria-labelledby="person" className="mt-16 bg-signal p-6 sm:p-10">
        <h2 id="person" className="text-3xl font-bold">
          What only a person can judge
        </h2>
        <p className="mt-4 max-w-[60ch] text-lg leading-relaxed">
          Whether the reading order makes sense, whether picture descriptions are good, colour contrast and
          plain language. No automated check settles those.
        </p>
      </section>
    </>
  );
}
