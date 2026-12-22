import type { MetadataRoute } from "next";

import { absolute } from "@/lib/site";

export const dynamic = "force-static";

export default function robots(): MetadataRoute.Robots {
  return {
    // The review console is for reviewers only and already sends noindex.
    rules: { userAgent: "*", allow: "/", disallow: "/review" },
    sitemap: absolute("/sitemap.xml"),
  };
}
