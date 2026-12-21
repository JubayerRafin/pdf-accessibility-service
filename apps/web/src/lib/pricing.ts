/**
 * Prices for the pricing page: the shape of the settings, the check that decides whether the page
 * can go live, and the estimate. The owner's values live in src/content/pricing.ts; nothing here
 * holds a real price. See docs/decisions/0020-pricing-page.md.
 *
 * Imports nothing with the "@/" alias, so the browser tests and the check script can load it too.
 */

/** One step of the per-page price. Pages are priced in steps, like tax brackets (no cliffs). */
export interface PriceStep {
  /** Shown on the card, for example "First pages". */
  name: string | null;
  /** The last page this step covers in one order; null for the last step (every page after). */
  upToPages: number | null;
  /** Price of one page in this step, in the currency below. */
  pricePerPage: number | null;
  /** Optional line under the price. */
  note?: string;
}

export interface PricingSettings {
  /** True only when every value is set and the page should be public. */
  publish: boolean;
  /** ISO 4217 code, for example "USD". */
  currency: string | null;
  /** One to four steps, in order; only the last has upToPages: null. */
  steps: PriceStep[];
  /** Smallest amount for one order; 0 for none. */
  minimumOrder: number | null;
  /** Extra per page on top of the step price; 0 for no extra. */
  extraPerPage: { scanned: number | null; forms: number | null };
  /** Pages of a free first file; 0 if there is no free first file. */
  freeFirstFilePages: number | null;
  /** Orders with more pages than this get a quote instead of the estimate; 0 for no limit. */
  quoteAbovePages: number | null;
  /** How long until fixed files are ready, as a phrase, for example "within 3 business days". */
  turnaround: string | null;
  /** Where people ask for a quote or a first file; shown as an email link. */
  contactEmail: string | null;
}

/** A complete, checked set of settings: every value is filled in. */
export interface Pricing {
  currency: string;
  steps: { name: string; fromPage: number; upToPages: number | null; pricePerPage: number; note?: string }[];
  minimumOrder: number;
  extraPerPage: { scanned: number; forms: number };
  freeFirstFilePages: number;
  quoteAbovePages: number;
  turnaround: string;
  contactEmail: string;
}

export type PricingCheck = { ok: true; pricing: Pricing } | { ok: false; problems: string[] };

const MONEY_MAX = 10_000;
const EMAIL = /^[^\s@<>()"',;]+@[^\s@<>()"',;]+\.[a-z]{2,}$/i;
// Words the site never uses about its own work (see docs/disclaimer.md and ADR 13).
export const BANNED_WORDS = /\b(compliant|compliance|guarantee[ds]?|certif(y|ied|ication))\b/i;

function money(v: number | null, field: string, problems: string[], allowZero: boolean): number {
  if (v === null || v === undefined) {
    problems.push(`${field} is not set`);
    return 0;
  }
  if (!Number.isFinite(v) || v < 0 || (!allowZero && v === 0) || v > MONEY_MAX)
    problems.push(`${field} must be ${allowZero ? "0 or more" : "more than 0"} and at most ${MONEY_MAX}`);
  else if (Math.round(v * 100) !== Number((v * 100).toFixed(6)))
    problems.push(`${field} must be in whole cents (two decimals at most)`);
  return v;
}

function wholePages(v: number | null, field: string, problems: string[]): number {
  if (v === null || v === undefined) {
    problems.push(`${field} is not set`);
    return 0;
  }
  if (!Number.isInteger(v) || v < 0 || v > 1_000_000)
    problems.push(`${field} must be a whole number, 0 or more`);
  return v;
}

function text(v: string | null, field: string, problems: string[], max: number): string {
  const t = (v ?? "").trim();
  if (!t) problems.push(`${field} is not set`);
  else if (t.length > max) problems.push(`${field} is longer than ${max} characters`);
  else if (BANNED_WORDS.test(t))
    problems.push(`${field} uses a word the site never uses (compliant, guarantee, certified)`);
  return t;
}

export function isCurrencyCode(code: string): boolean {
  if (!/^[A-Z]{3}$/.test(code)) return false;
  try {
    return Intl.supportedValuesOf("currency").includes(code);
  } catch {
    return false;
  }
}

/**
 * Checks every value. Returns the settings in a filled-in form, or the list of what is missing or
 * wrong. `publish` is not looked at here: see pricingIsLive.
 */
export function checkPricing(s: PricingSettings): PricingCheck {
  const problems: string[] = [];

  const currency = (s.currency ?? "").trim().toUpperCase();
  if (!currency) problems.push("currency is not set");
  else if (!isCurrencyCode(currency))
    problems.push(`currency "${s.currency}" is not an ISO 4217 code such as USD`);

  const steps: Pricing["steps"] = [];
  if (!Array.isArray(s.steps) || s.steps.length === 0) problems.push("steps: add at least one price step");
  else if (s.steps.length > 4) problems.push("steps: four at most, so the cards stay readable");
  else {
    let from = 1;
    s.steps.forEach((step, i) => {
      const f = `steps[${i}]`;
      const name = text(step.name, `${f}.name`, problems, 40);
      const price = money(step.pricePerPage, `${f}.pricePerPage`, problems, false);
      const last = i === s.steps.length - 1;
      let upTo: number | null = null;
      if (last) {
        if (step.upToPages !== null)
          problems.push(`${f}.upToPages must be null: the last step covers every page after`);
      } else if (step.upToPages === null || !Number.isInteger(step.upToPages) || step.upToPages < from)
        problems.push(`${f}.upToPages must be a whole number of at least ${from}`);
      else upTo = step.upToPages;
      if (step.note !== undefined) text(step.note, `${f}.note`, problems, 80);
      if (i > 0 && steps[i - 1] && price > steps[i - 1].pricePerPage)
        problems.push(`${f}.pricePerPage is higher than the step before; later steps cost the same or less`);
      steps.push({
        name,
        fromPage: from,
        upToPages: upTo,
        pricePerPage: price,
        ...(step.note ? { note: step.note.trim() } : {}),
      });
      from = (upTo ?? from) + 1;
    });
  }

  const minimumOrder = money(s.minimumOrder, "minimumOrder", problems, true);
  const scanned = money(s.extraPerPage?.scanned ?? null, "extraPerPage.scanned", problems, true);
  const forms = money(s.extraPerPage?.forms ?? null, "extraPerPage.forms", problems, true);
  const freeFirstFilePages = wholePages(s.freeFirstFilePages, "freeFirstFilePages", problems);
  const quoteAbovePages = wholePages(s.quoteAbovePages, "quoteAbovePages", problems);
  const turnaround = text(s.turnaround, "turnaround", problems, 60);
  const contactEmail = (s.contactEmail ?? "").trim();
  if (!contactEmail) problems.push("contactEmail is not set");
  else if (!EMAIL.test(contactEmail)) problems.push(`contactEmail "${contactEmail}" is not an email address`);

  if (problems.length) return { ok: false, problems };
  return {
    ok: true,
    pricing: {
      currency,
      steps,
      minimumOrder,
      extraPerPage: { scanned, forms },
      freeFirstFilePages,
      quoteAbovePages,
      turnaround,
      contactEmail,
    },
  };
}

/** The page is public only when the owner says so and every value checks out. */
export function pricingIsLive(s: PricingSettings): boolean {
  return s.publish === true && checkPricing(s).ok;
}

export interface EstimateInput {
  pages: number;
  scannedPages?: number;
  formPages?: number;
}

export type Estimate =
  | { kind: "invalid"; message: string }
  | { kind: "quote"; pages: number }
  | {
      kind: "price";
      pages: number;
      lines: { label: string; pages: number; pricePerPage: number; amount: number }[];
      subtotal: number;
      minimumApplied: boolean;
      total: number;
    };

const cents = (n: number) => Math.round(n * 100);

/**
 * Estimate for one order. Steps work like tax brackets: with a first step up to 100 pages, page
 * 101 onwards is priced at the second step. Scanned pages and pages with form fields are counted
 * in `pages` and add their extra on top. Amounts are summed in whole cents.
 */
export function estimate(p: Pricing, input: EstimateInput): Estimate {
  const pages = input.pages;
  const scanned = input.scannedPages ?? 0;
  const forms = input.formPages ?? 0;
  for (const [v, what] of [
    [pages, "Pages"],
    [scanned, "Scanned pages"],
    [forms, "Pages with form fields"],
  ] as const)
    if (!Number.isInteger(v) || v < 0)
      return { kind: "invalid", message: `${what} must be a whole number, 0 or more.` };
  if (pages < 1) return { kind: "invalid", message: "Enter at least 1 page." };
  if (scanned > pages || forms > pages)
    return {
      kind: "invalid",
      message:
        "Scanned pages and pages with form fields are part of the total, so they can't be more than it.",
    };
  if (p.quoteAbovePages > 0 && pages > p.quoteAbovePages) return { kind: "quote", pages };

  const lines: { label: string; pages: number; pricePerPage: number; amount: number }[] = [];
  let left = pages;
  for (const s of p.steps) {
    if (left <= 0) break;
    const span = s.upToPages === null ? left : Math.min(left, s.upToPages - s.fromPage + 1);
    lines.push({
      label:
        s.upToPages === null
          ? `Pages ${s.fromPage.toLocaleString("en-US")} and up`
          : `Pages ${s.fromPage.toLocaleString("en-US")} to ${s.upToPages.toLocaleString("en-US")}`,
      pages: span,
      pricePerPage: s.pricePerPage,
      amount: (cents(s.pricePerPage) * span) / 100,
    });
    left -= span;
  }
  if (scanned > 0 && p.extraPerPage.scanned > 0)
    lines.push({
      label: "Scanned pages (extra)",
      pages: scanned,
      pricePerPage: p.extraPerPage.scanned,
      amount: (cents(p.extraPerPage.scanned) * scanned) / 100,
    });
  if (forms > 0 && p.extraPerPage.forms > 0)
    lines.push({
      label: "Pages with form fields (extra)",
      pages: forms,
      pricePerPage: p.extraPerPage.forms,
      amount: (cents(p.extraPerPage.forms) * forms) / 100,
    });

  const subtotal = lines.reduce((sum, l) => sum + cents(l.amount), 0) / 100;
  const minimumApplied = cents(subtotal) < cents(p.minimumOrder);
  return {
    kind: "price",
    pages,
    lines,
    subtotal,
    minimumApplied,
    total: minimumApplied ? p.minimumOrder : subtotal,
  };
}

export function formatMoney(amount: number, currency: string): string {
  return new Intl.NumberFormat("en-US", { style: "currency", currency }).format(amount);
}

export function formatPages(n: number): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? "page" : "pages"}`;
}
