import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { UploadPortal } from "@/components/upload/UploadPortal";
import { HAS_ENGINE } from "@/lib/engine";

export const metadata: Metadata = {
  title: "Send PDFs and Word files to be fixed",
  description:
    "For pilot clients: upload PDFs and Word files, follow them through the queue, and download the fixed files.",
  robots: { index: false, follow: false },
};

export default function UploadPage() {
  if (!HAS_ENGINE) notFound();
  return <UploadPortal />;
}
