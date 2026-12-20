import "./globals.css";

import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { MotionProvider } from "@/components/motion/MotionProvider";
import { Footer } from "@/components/ui/Footer";
import { Header } from "@/components/ui/Header";
import { NO_FLASH_SCRIPT } from "@/lib/motion/preference";

import { geistMono, geistSans } from "./fonts";

export const metadata: Metadata = {
  title: { default: "Free PDF accessibility checker", template: "%s · PDF accessibility checker" },
  description:
    "Check a PDF for common screen reader problems in your browser. 25 automated checks, plain-language fixes, and the file never leaves your device.",
};

export const viewport: Viewport = { themeColor: "#070B18", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: NO_FLASH_SCRIPT }} />
      </head>
      <body className="antialiased">
        <a
          href="#main"
          className="fixed top-2 left-2 z-50 -translate-y-24 rounded-md bg-button px-4 py-3 font-semibold text-white focus:translate-y-0"
        >
          Skip to main content
        </a>
        <MotionProvider>
          <Header />
          <main id="main" tabIndex={-1} className="outline-none">
            {children}
          </main>
          <Footer />
        </MotionProvider>
      </body>
    </html>
  );
}
