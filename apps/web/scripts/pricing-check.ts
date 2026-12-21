// Says whether the pricing page is ready to publish, and what is still missing or wrong in
// src/content/pricing.ts. Run: pnpm --filter web pricing:check
import { PRICING } from "../src/content/pricing";
import { checkPricing, formatMoney } from "../src/lib/pricing";

const r = checkPricing(PRICING);
if (!r.ok) {
  console.log("The pricing page is hidden. Still to set or fix in apps/web/src/content/pricing.ts:");
  for (const p of r.problems) console.log(`  - ${p}`);
  process.exit(process.argv.includes("--strict") ? 1 : 0);
}
const p = r.pricing;
console.log("Every value is set:");
for (const s of p.steps)
  console.log(
    `  ${s.name}: ${formatMoney(s.pricePerPage, p.currency)} a page, pages ${s.fromPage}${s.upToPages ? ` to ${s.upToPages}` : " onwards"}`,
  );
console.log(
  `  minimum order ${formatMoney(p.minimumOrder, p.currency)}, free first file ${p.freeFirstFilePages} pages, ready ${p.turnaround}, contact ${p.contactEmail}`,
);
console.log(
  PRICING.publish
    ? "publish is true: the page is live, linked in the menu and footer, and in the sitemap."
    : "publish is false: the page is still hidden. Preview it with PRICING_PREVIEW=1 pnpm --filter web dev, then set publish: true.",
);
