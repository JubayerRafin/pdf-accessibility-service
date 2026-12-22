import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const config = [
  ...nextVitals,
  ...nextTs,
  {
    // Plain <a> links on purpose: the site is a few static pages, and dropping next/link keeps
    // about 3 KB of router code and the background page prefetches off the landing page.
    rules: { "@next/next/no-html-link-for-pages": "off" },
  },
  {
    ignores: [
      ".next/**",
      "out/**",
      ".wrangler/**",
      "public/**",
      "node_modules/**",
      "next-env.d.ts",
      "test-results/**",
    ],
  },
];

export default config;
