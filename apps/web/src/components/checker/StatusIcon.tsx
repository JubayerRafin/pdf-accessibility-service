import type { Status } from "@/lib/checker/types";

export const STATUS_WORD: Record<Status, string> = {
  pass: "Passed",
  warn: "Check",
  fail: "Problem",
  na: "Not applicable",
  unknown: "Could not check",
};

export const STATUS_COLOR: Record<Status, string> = {
  pass: "text-pass",
  warn: "text-warn",
  fail: "text-fail",
  na: "text-subtle",
  unknown: "text-muted",
};

/** Always shown with a word next to it: colour is never the only signal. */
export function StatusIcon({ status, className = "" }: { status: Status; className?: string }) {
  const common = {
    width: 18,
    height: 18,
    viewBox: "0 0 20 20",
    "aria-hidden": true as const,
    className: `${STATUS_COLOR[status]} ${className}`,
  };
  if (status === "pass")
    return (
      <svg {...common} fill="none">
        <circle cx="10" cy="10" r="8.5" stroke="currentColor" strokeWidth="1.5" />
        <path
          d="M6 10.4l2.6 2.6L14 7.6"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  if (status === "fail")
    return (
      <svg {...common} fill="none">
        <circle cx="10" cy="10" r="8.5" stroke="currentColor" strokeWidth="1.5" />
        <path d="M7 7l6 6M13 7l-6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    );
  if (status === "warn" || status === "unknown")
    return (
      <svg {...common} fill="none">
        <path d="M10 2.5l8 14.5H2L10 2.5z" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
        <path d="M10 8v4M10 14.6v.2" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    );
  return (
    <svg {...common} fill="none">
      <circle cx="10" cy="10" r="8.5" stroke="currentColor" strokeWidth="1.5" />
      <path d="M6.5 10h7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}
