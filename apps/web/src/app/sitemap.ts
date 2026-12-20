import type { MetadataRoute } from "next";

import { GUIDES, guidePath } from "@/lib/guides";
import { absolute } from "@/lib/site";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { url: absolute("/"), changeFrequency: "monthly", priority: 1 },
    { url: absolute("/guides"), changeFrequency: "monthly", priority: 0.8 },
    ...GUIDES.map((g) => ({
      url: absolute(guidePath(g.slug)),
      lastModified: g.checked,
      changeFrequency: "monthly" as const,
      priority: 0.7,
    })),
  ];
}
