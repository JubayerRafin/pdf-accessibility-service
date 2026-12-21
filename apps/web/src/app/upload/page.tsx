import type { Metadata } from "next";

import { UploadPortal } from "@/components/upload/UploadPortal";

export const metadata: Metadata = {
  title: "Send PDFs and Word files to be fixed",
  description:
    "For pilot clients: upload PDFs and Word files, follow them through the queue, and download the fixed files.",
  robots: { index: false, follow: false },
};

export default function UploadPage() {
  return <UploadPortal />;
}
