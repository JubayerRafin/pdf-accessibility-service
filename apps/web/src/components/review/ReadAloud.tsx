"use client";

import { useState } from "react";

import { reviewApi } from "@/lib/review/api";
import type { ReadAloud as ReadAloudData, ReadAloudLine } from "@/lib/review/types";

const KIND: Record<string, string> = {
  H: "Heading",
  P: "Paragraph",
  LI: "List item",
  TR: "Table row",
  Figure: "Picture",
  Formula: "Formula",
  Caption: "Caption",
  TOCI: "Contents entry",
  Note: "Note",
  Quote: "Quote",
  BlockQuote: "Quote",
  Code: "Code",
  Form: "Form field",
};

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function kindLabel(line: Pick<ReadAloudLine, "kind" | "header">) {
  const h = /^H([1-6])$/.exec(line.kind);
  if (h) return `Heading ${h[1]}`;
  if (line.kind === "TR" && line.header) return "Header row";
  return KIND[line.kind] ?? line.kind;
}

/** Counts a reviewer should see first: where a screen reader user would get stuck. */
export function readAloudSummary(lines: ReadAloudLine[]) {
  return {
    headings: lines.filter((l) => /^H[1-6]?$/.test(l.kind)).length,
    undescribed: lines.filter(
      (l) => (l.kind === "Figure" || l.kind === "Formula") && (l.empty || l.text === "Description needed"),
    ).length,
    empty: lines.filter((l) => l.empty && l.kind !== "Figure" && l.kind !== "Formula").length,
    odd: lines.filter((l) => l.odd).length,
  };
}

/** The fixed file's tagged text, in the order a screen reader reads it. Loaded when opened. */
export function ReadAloud(props: { token: string; jobId: string }) {
  const [data, setData] = useState<ReadAloudData | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      setData(await reviewApi.readAloud(props.token, props.jobId));
    } catch (e) {
      setError(e instanceof Error ? e.message : "The read-aloud view could not be loaded.");
    } finally {
      setLoading(false);
    }
  };
  const s = data ? readAloudSummary(data.lines) : null;

  return (
    <details
      className="rounded-md border border-line p-3"
      onToggle={(e) => {
        if ((e.target as HTMLDetailsElement).open && !data && !loading) void load();
      }}
    >
      <summary className="cursor-pointer font-semibold">Read it as a screen reader will</summary>
      <div className="mt-3 space-y-3 text-sm">
        <p className="text-muted">
          The fixed file&apos;s tags, in the order a screen reader reads them. Decoration, page headers and
          footers are left out because they are not read.
        </p>
        {loading && <p role="status">Reading the fixed file…</p>}
        {error && (
          <p role="alert" className="text-fail">
            {error}
          </p>
        )}
        {data && !data.tagged && (
          <p>The fixed file has no tags, so a screen reader reads its text without structure.</p>
        )}
        {data && s && data.tagged && (
          <>
            <ul className="flex flex-wrap gap-x-4 gap-y-1" aria-label="What stands out">
              <li>{count(s.headings, "heading", "headings")}</li>
              <li className={s.undescribed ? "text-warn" : undefined}>
                {count(s.undescribed, "picture", "pictures")} without a description
              </li>
              <li className={s.empty ? "text-warn" : undefined}>
                {count(s.empty, "empty item", "empty items")}
              </li>
              <li className={s.odd ? "text-warn" : undefined}>
                {count(s.odd, "line", "lines")} with unreadable characters
              </li>
            </ul>
            {s.headings === 0 && (
              <p className="text-warn">
                No headings: a screen reader user can&apos;t jump from section to section in this file.
              </p>
            )}
            {s.odd > 0 && (
              <p className="text-warn">
                Lines marked &quot;unreadable characters&quot; hold letters the file maps to the wrong
                character (often Word&apos;s &quot;ti&quot; and &quot;fi&quot; joined letters) or a symbol
                font&apos;s private characters. A screen reader may skip them or say something else.
              </p>
            )}
            {/* scrolls on its own: focusable so keyboard users can scroll it (WCAG 2.1.1) */}
            <ol
              className="max-h-[32rem] space-y-1 overflow-y-auto rounded-md border border-line p-2"
              tabIndex={0}
              aria-label="The fixed file in reading order"
            >
              {data.lines.map((l, i) => (
                <li key={i} className="flex gap-2" style={{ paddingLeft: `${l.depth * 1.25}rem` }}>
                  <span className="w-28 shrink-0 text-muted">
                    {kindLabel(l)}
                    {l.page !== null && <span className="sr-only">, page {l.page + 1}</span>}
                  </span>
                  <span className="min-w-0 flex-1">
                    {l.empty ? (
                      <em className="text-warn">
                        {l.kind === "Figure" || l.kind === "Formula"
                          ? "no description: a screen reader says only that there is a picture"
                          : "empty: announced with nothing to read"}
                      </em>
                    ) : (
                      l.text
                    )}
                    {l.odd && <span className="ml-2 text-warn">(unreadable characters)</span>}
                  </span>
                  {l.page !== null && (
                    <span className="shrink-0 text-muted" aria-hidden="true">
                      p. {l.page + 1}
                    </span>
                  )}
                </li>
              ))}
            </ol>
            {data.truncated && (
              <p className="text-muted">Only the first {data.lines.length} lines are shown.</p>
            )}
            <button
              type="button"
              onClick={() => void load()}
              className="rounded-md border border-line px-3 py-1.5"
            >
              Read the file again
            </button>
          </>
        )}
      </div>
    </details>
  );
}
