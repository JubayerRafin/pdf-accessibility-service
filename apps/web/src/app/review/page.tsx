import type { Metadata } from "next";

import { ReviewConsole } from "@/components/review/ReviewConsole";

export const metadata: Metadata = {
  title: "Review console",
  description: "Where a person checks every fixed file before it goes back.",
  robots: { index: false, follow: false },
};

export default function ReviewPage() {
  return <ReviewConsole />;
}
