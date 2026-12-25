import createMDX from "@next/mdx";
import type { NextConfig } from "next";

import { ENGINE_URL } from "./src/lib/engine";
import { headerRules } from "./src/lib/site-headers";

// STATIC_EXPORT=1 writes the whole site as plain files into out/, for Cloudflare
// (scripts/build-cloudflare.ts, ADR 23). Plain files can't carry headers, so there they come from
// out/_headers; everywhere else Next.js sends them.
const staticExport = process.env.STATIC_EXPORT === "1";

const nextConfig: NextConfig = {
  pageExtensions: ["ts", "tsx", "mdx"],
  poweredByHeader: false,
  ...(staticExport
    ? { output: "export" as const }
    : {
        async headers() {
          return process.env.NODE_ENV === "production" ? headerRules(ENGINE_URL) : [];
        },
      }),
};

export default createMDX({})(nextConfig);
