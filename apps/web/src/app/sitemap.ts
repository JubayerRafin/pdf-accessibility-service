import type { MetadataRoute } from "next";

import { GUIDES, guidePath } from "@/lib/guides";
import { PRICING_LIVE } from "@/lib/pricing-page";
import { absolute } from "@/lib/site";

export const dynamic = "force-static";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { url: absolute("/"), changeFrequency: "monthly", priority: 1 },
    { url: absolute("/see-it-work"), changeFrequency: "monthly", priority: 0.9 },
    { url: absolute("/how-we-check"), changeFrequency: "monthly", priority: 0.5 },
    { url: absolute("/privacy"), changeFrequency: "yearly", priority: 0.2 },
    { url: absolute("/terms"), changeFrequency: "yearly", priority: 0.2 },
    { url: absolute("/guides"), changeFrequency: "monthly", priority: 0.8 },
    // listed only once the owner has set prices and published them (src/content/pricing.ts)
    ...(PRICING_LIVE
      ? [{ url: absolute("/pricing"), changeFrequency: "monthly" as const, priority: 0.8 }]
      : []),
    ...GUIDES.map((g) => ({
      url: absolute(guidePath(g.slug)),
      lastModified: g.checked,
      changeFrequency: "monthly" as const,
      priority: 0.7,
    })),
  ];
}
