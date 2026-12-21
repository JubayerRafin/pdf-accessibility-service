"use client";

import { useId, useState } from "react";

import { estimate, formatMoney, formatPages, type Pricing } from "@/lib/pricing";

function toCount(v: string): number {
  if (v.trim() === "") return 0;
  const n = Number(v);
  return Number.isFinite(n) ? n : NaN;
}

function Field({
  id,
  label,
  hint,
  value,
  onChange,
}: {
  id: string;
  label: string;
  hint?: string;
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div>
      <label htmlFor={id} className="block font-medium">
        {label}
      </label>
      {hint && (
        <p id={`${id}-hint`} className="mt-1 text-sm text-muted">
          {hint}
        </p>
      )}
      <input
        id={id}
        type="number"
        inputMode="numeric"
        min={0}
        step={1}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-describedby={hint ? `${id}-hint` : undefined}
        className="mt-2 min-h-11 w-full rounded-[10px] border border-line bg-bg px-3 py-2 font-mono text-lg tabular-nums text-text"
      />
    </div>
  );
}

/** Works out an order's price from the settings, as the visitor types. */
export function Estimator({ pricing }: { pricing: Pricing }) {
  const id = useId();
  const [pages, setPages] = useState("120");
  const [scanned, setScanned] = useState("0");
  const [forms, setForms] = useState("0");
  const showScanned = pricing.extraPerPage.scanned > 0;
  const showForms = pricing.extraPerPage.forms > 0;

  const result = estimate(pricing, {
    pages: toCount(pages),
    scannedPages: showScanned ? toCount(scanned) : 0,
    formPages: showForms ? toCount(forms) : 0,
  });
  const fmt = (n: number) => formatMoney(n, pricing.currency);

  let summary: string;
  if (result.kind === "invalid") summary = result.message;
  else if (result.kind === "quote")
    summary = `For more than ${formatPages(pricing.quoteAbovePages)} in one order, ask for a quote.`;
  else
    summary = `Estimate for ${formatPages(result.pages)}: ${fmt(result.total)}${
      result.minimumApplied ? ` (the minimum order)` : ""
    }.`;

  return (
    <div className="card grid gap-8 p-6 sm:p-8 lg:grid-cols-[1fr_1.2fr]">
      <form className="space-y-5" onSubmit={(e) => e.preventDefault()} aria-labelledby={`${id}-title`}>
        <h3 id={`${id}-title`} className="text-xl font-semibold">
          Your order
        </h3>
        <Field id={`${id}-pages`} label="Pages in total" value={pages} onChange={setPages} />
        {showScanned && (
          <Field
            id={`${id}-scanned`}
            label="Of these, scanned pages"
            hint="Pages that are pictures of paper, with no text you can select."
            value={scanned}
            onChange={setScanned}
          />
        )}
        {showForms && (
          <Field
            id={`${id}-forms`}
            label="Of these, pages with form fields"
            hint="Pages with boxes to type into or tick."
            value={forms}
            onChange={setForms}
          />
        )}
      </form>
      <div>
        <p
          role="status"
          className="font-mono text-2xl font-semibold tabular-nums sm:text-3xl"
          data-testid="estimate-summary"
        >
          {summary}
        </p>
        {result.kind === "price" && (
          <table className="mt-6 w-full text-sm">
            <caption className="sr-only">How the estimate adds up</caption>
            <thead>
              <tr className="text-left text-muted">
                <th scope="col" className="pb-2 font-medium">
                  Part
                </th>
                <th scope="col" className="pb-2 text-right font-medium">
                  Pages
                </th>
                <th scope="col" className="pb-2 text-right font-medium">
                  Amount
                </th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {result.lines.map((l) => (
                <tr key={l.label} className="border-t border-line">
                  <th scope="row" className="py-2 pr-3 text-left font-normal">
                    {l.label}
                    <span className="block text-muted">{fmt(l.pricePerPage)} a page</span>
                  </th>
                  <td className="py-2 text-right font-mono">{l.pages.toLocaleString("en-US")}</td>
                  <td className="py-2 text-right font-mono">{fmt(l.amount)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              {result.minimumApplied && (
                <tr className="border-t border-line text-muted">
                  <th scope="row" colSpan={2} className="py-2 text-left font-normal">
                    Minimum order (the parts add up to {fmt(result.subtotal)})
                  </th>
                  <td className="py-2 text-right font-mono">{fmt(pricing.minimumOrder)}</td>
                </tr>
              )}
              <tr className="border-t border-line">
                <th scope="row" colSpan={2} className="py-2 text-left">
                  Estimate
                </th>
                <td className="py-2 text-right font-mono font-semibold">{fmt(result.total)}</td>
              </tr>
            </tfoot>
          </table>
        )}
        <p className="mt-4 text-sm text-muted">
          An estimate, not an invoice. We confirm the page count when we receive the files.
          {pricing.freeFirstFilePages > 0 && " The free first file is not taken off here."}
        </p>
      </div>
    </div>
  );
}
