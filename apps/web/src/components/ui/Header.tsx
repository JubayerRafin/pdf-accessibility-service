import Link from "next/link";

import { ReduceMotionToggle } from "@/components/motion/ReduceMotionToggle";

export function Header() {
  return (
    <header className="sticky top-0 z-40 border-b border-line/70 bg-bg/80 backdrop-blur-md">
      <div className="container-x flex min-h-16 flex-wrap items-center justify-between gap-x-6 gap-y-2 py-2">
        <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
          <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none">
            <rect x="4" y="2.5" width="16" height="19" rx="2.5" stroke="#22D3EE" strokeWidth="1.6" />
            <path d="M8 8h8M8 12h5M8 16h7" stroke="#EAF1FF" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
          <span>PDF accessibility checker</span>
        </Link>
        <nav aria-label="Main" className="order-3 w-full sm:order-none sm:w-auto">
          <ul className="flex gap-5 text-sm text-muted">
            <li>
              <Link className="inline-block py-2 hover:text-text" href="/#check">
                Checker
              </Link>
            </li>
            <li>
              <Link className="inline-block py-2 hover:text-text" href="/#how">
                How it works
              </Link>
            </li>
            <li>
              <Link className="inline-block py-2 hover:text-text" href="/guides">
                Guides
              </Link>
            </li>
          </ul>
        </nav>
        <ReduceMotionToggle />
      </div>
    </header>
  );
}
