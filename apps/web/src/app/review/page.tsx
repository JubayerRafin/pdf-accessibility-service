import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ReviewConsole } from "@/components/review/ReviewConsole";
import { HAS_ENGINE } from "@/lib/engine";

export const metadata: Metadata = {
  title: "Review console",
  description: "Where a person checks every fixed file before it goes back.",
  robots: { index: false, follow: false },
};

export default function ReviewPage() {
  if (!HAS_ENGINE) notFound();
  return <ReviewConsole />;
}
