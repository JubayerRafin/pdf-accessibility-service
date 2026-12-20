import "server-only";

import { readFileSync } from "node:fs";
import { join } from "node:path";

import { CHECK_IDS } from "@/lib/checker/copy";

const RESULTS = join(process.cwd(), "..", "..", "eval", "results");

export interface SiteStats {
  checks: number;
  agreementPct: string;
  pairs: number;
  files: number;
  medianMs: number;
  generatedAt: string;
}

/** Real numbers from eval/results, read at build time. */
export function getStats(): SiteStats {
  const agreement = JSON.parse(readFileSync(join(RESULTS, "agreement.json"), "utf8"));
  const checker = JSON.parse(readFileSync(join(RESULTS, "checker.json"), "utf8"));
  const ms = (checker.files as { ms?: number; error?: string }[])
    .filter((f) => !f.error && typeof f.ms === "number")
    .map((f) => f.ms as number)
    .sort((a, b) => a - b);
  return {
    checks: CHECK_IDS.length,
    agreementPct: (agreement.summary.agreement * 100).toFixed(1),
    pairs: agreement.summary.pairs,
    files: ms.length,
    medianMs: ms[Math.floor(ms.length / 2)] ?? 0,
    generatedAt: String(agreement.generated_at).slice(0, 10),
  };
}
