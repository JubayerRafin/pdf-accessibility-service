import createMDX from "@next/mdx";
import type { NextConfig } from "next";

// connect-src 'self' means the page cannot send a file to any other site, even by mistake.
const csp = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  "connect-src 'self'",
  "worker-src 'self' blob:",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

// The review console (reviewer only) and the upload page for pilot clients also talk to the
// engine API, and nothing else.
const engineOrigin = new URL(process.env.NEXT_PUBLIC_ENGINE_URL ?? "http://localhost:8000").origin;
const reviewCsp = csp.replace("connect-src 'self'", `connect-src 'self' ${engineOrigin}`);

const nextConfig: NextConfig = {
  pageExtensions: ["ts", "tsx", "mdx"],
  poweredByHeader: false,
  async headers() {
    if (process.env.NODE_ENV !== "production") return [];
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: csp },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
      {
        source: "/review",
        headers: [
          { key: "Content-Security-Policy", value: reviewCsp },
          { key: "X-Robots-Tag", value: "noindex" },
        ],
      },
      {
        source: "/upload",
        headers: [
          { key: "Content-Security-Policy", value: reviewCsp },
          { key: "X-Robots-Tag", value: "noindex" },
        ],
      },
    ];
  },
};

export default createMDX({})(nextConfig);
