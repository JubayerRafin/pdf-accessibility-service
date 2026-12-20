import type { AttentionItem } from "@/lib/review/types";

const WORDS: Record<AttentionItem["status"], string> = {
  failed: "Could not be fixed",
  rejected: "Not released",
};

function when(iso: string): string {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

/**
 * Files whose clients were told "we will look at it and contact you". Without this list a
 * failed run was only visible in the worker's log, so the promise could quietly be broken.
 */
export function Attention({ items }: { items: AttentionItem[] | null }) {
  if (!Array.isArray(items) || items.length === 0) return null;
  return (
    <section aria-labelledby="attention-h" className="mt-8">
      <h2 id="attention-h" className="text-xl font-semibold">
        Clients waiting to hear from you ({items.length})
      </h2>
      <p className="mt-1 max-w-2xl text-sm text-muted">
        Each client was told someone would look at these files and contact them. They are deleted on the date
        shown, like every other file.
      </p>
      <ul className="mt-3 divide-y divide-line rounded-card border border-warn/60">
        {items.map((a) => (
          <li key={a.id} className="p-3 text-sm">
            <p>
              <span className="font-semibold break-all">{a.file_name ?? a.id.slice(0, 8)}</span>
              {a.client ? <span> · {a.client}</span> : null}
              {a.pages ? <span> · {a.pages} page(s)</span> : null}
            </p>
            <p className="mt-1">
              <span className="text-warn">{WORDS[a.status]}</span>, {when(a.updated_at)}
              {a.expires_at ? `, deleted ${when(a.expires_at)}` : ""}
            </p>
            <p className="mt-1 break-words text-muted">{a.reason}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
