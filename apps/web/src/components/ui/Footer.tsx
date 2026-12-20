import Link from "next/link";

import { DISCLAIMER } from "@/lib/checker/disclaimer";

export function Footer() {
  return (
    <footer className="mt-24 border-t border-line/70">
      <div className="container-x grid gap-6 py-10 text-sm text-muted md:grid-cols-[2fr_1fr]">
        <p className="max-w-prose">{DISCLAIMER}</p>
        <div className="space-y-2 md:text-right">
          <p>
            Built by MD Jubayer Hossain.{" "}
            <a
              className="underline underline-offset-4 hover:text-text"
              href="https://github.com/JubayerRafin/pdf-accessibility-service"
            >
              Source on GitHub
            </a>
          </p>
          <nav aria-label="Legal">
            <ul className="flex gap-5 md:justify-end">
              <li>
                <Link
                  className="inline-block py-2 underline underline-offset-4 hover:text-text"
                  href="/privacy"
                >
                  Privacy
                </Link>
              </li>
              <li>
                <Link
                  className="inline-block py-2 underline underline-offset-4 hover:text-text"
                  href="/terms"
                >
                  Terms
                </Link>
              </li>
            </ul>
          </nav>
        </div>
      </div>
    </footer>
  );
}
