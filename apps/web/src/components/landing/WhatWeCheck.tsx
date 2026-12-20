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
    <section aria-labelledby="what" className="container-x mt-28">
      <p className="eyebrow">What the checker looks at</p>
      <h2 id="what" className="mt-3 text-3xl font-semibold sm:text-4xl">
        25 checks, in five groups
      </h2>
      <div className="mt-10 grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
        {GROUPS.map(([g, title]) => (
          <div key={g}>
            <h3 className="border-b border-line pb-2 font-mono text-sm text-accent">{title}</h3>
            <ul className="mt-3 space-y-2 text-muted">
              {CHECK_IDS.filter((id) => COPY[id].group === g).map((id) => (
                <li key={id}>{COPY[id].label}</li>
              ))}
            </ul>
          </div>
        ))}
        <div className="rounded-[12px] border border-dashed border-line p-5 text-sm text-muted">
          <h3 className="font-semibold text-text">Not checked by any machine</h3>
          <p className="mt-2">
            Whether the reading order makes sense, whether picture descriptions are good, colour contrast and
            plain language. A person still needs to look at those.
          </p>
        </div>
      </div>
    </section>
  );
}
