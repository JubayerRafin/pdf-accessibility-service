import localFont from "next/font/local";

// Schibsted Grotesk, self-hosted. "optional" display: on a slow first visit the fallback stays for
// that page view instead of swapping late, which keeps LCP and layout steady.
// A Latin-only subset with weights 400-700, made by scripts/subset-fonts.sh.
export const siteFont = localFont({
  src: "./fonts/SchibstedGrotesk-Latin-400-700.woff2",
  variable: "--font-site",
  weight: "400 700",
  display: "optional",
  adjustFontFallback: "Arial",
  fallback: ["ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "Arial", "sans-serif"],
});
