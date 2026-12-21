import type { ClientFile } from "./types";

/** `#access=pk_...` from an access link, or "" when the address has none. */
export function tokenFromHash(hash: string): string {
  const m = /(?:^#|&)access=(pk_[A-Za-z0-9_-]{16,96})(?:&|$)/.exec(hash);
  return m ? m[1] : "";
}

export function isUploadable(name: string): "pdf" | "docx" | "zip" | null {
  const lower = name.toLowerCase();
  if (lower.endsWith(".pdf")) return "pdf";
  if (lower.endsWith(".docx")) return "docx";
  if (lower.endsWith(".zip")) return "zip";
  return null;
}

export function formatBytes(n: number): string {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(iso: string): string {
  const d = new Date(iso.length === 10 ? `${iso}T12:00:00Z` : iso);
  return new Intl.DateTimeFormat("en", { dateStyle: "medium" }).format(d);
}

export function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

/** The status line shown for one file, with its place in the queue or current step. */
export function statusLine(f: ClientFile): string {
  if (f.status === "waiting" && f.queue_position) {
    return f.queue_position === 1 ? "Waiting in line: next" : `Waiting in line: number ${f.queue_position}`;
  }
  if (f.status === "fixing" && f.step) return `Being fixed: ${f.step.toLowerCase()}`;
  return f.status_text;
}

/** Sentences for the live region when files change state between two polls. */
export function changes(before: ClientFile[], after: ClientFile[]): string[] {
  const old = new Map(before.map((f) => [f.id, f.status]));
  const out: string[] = [];
  for (const f of after) {
    const was = old.get(f.id);
    if (was === undefined || was === f.status) continue;
    if (f.status === "ready") out.push(`${f.name} is ready to download.`);
    else if (f.status === "in_review") out.push(`${f.name} is fixed and a person is checking it.`);
    else if (f.status === "failed") out.push(`${f.name} could not be fixed.`);
    else if (f.status === "not_released") out.push(`${f.name} was not released.`);
  }
  return out;
}
