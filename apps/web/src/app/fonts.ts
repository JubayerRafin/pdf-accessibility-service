import localFont from "next/font/local";

// Geist, self-hosted. "optional" display: on a slow first visit the fallback stays for that
// page view instead of swapping late, which keeps LCP and layout steady.
// The files are Latin-only subsets with weights 400-700 (about 25 KB each instead of 70 KB),
// made by scripts/subset-fonts.sh. Both fonts appear above the fold, so both are on the path
// to the first paint.
export const geistSans = localFont({
  src: "./fonts/Geist-Latin-400-700.woff2",
  variable: "--font-geist-sans",
  weight: "400 700",
  display: "optional",
  adjustFontFallback: "Arial",
  fallback: ["ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "Arial", "sans-serif"],
});

export const geistMono = localFont({
  src: "./fonts/GeistMono-Latin-400-700.woff2",
  variable: "--font-geist-mono",
  weight: "400 700",
  display: "optional",
  preload: false,
  fallback: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
});
