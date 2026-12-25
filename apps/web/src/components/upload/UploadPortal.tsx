"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { ClientError, clientApi, putFile } from "@/lib/client/api";
import {
  changes,
  formatBytes,
  formatDate,
  formatDateTime,
  isUploadable,
  statusLine,
  tokenFromHash,
} from "@/lib/client/format";
import type { BatchDetail, BatchSummary, ClientFile, Me, Skipped } from "@/lib/client/types";

const TOKEN_KEY = "access-token";
const POLL_MS = 5000;

type Sending = {
  name: string;
  size: number;
  share: number;
  state: "sending" | "added" | "error";
  note: string;
};

const STATUS_STYLE: Record<ClientFile["status"], string> = {
  waiting: "border-line text-muted",
  fixing: "border-accent/60 text-accent",
  in_review: "border-warn/60 text-warn",
  ready: "border-pass/60 text-pass",
  not_released: "border-fail/60 text-fail",
  failed: "border-fail/60 text-fail",
  deleted: "border-line text-muted",
};

export function UploadPortal() {
  const [token, setToken] = useState("");
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [announce, setAnnounce] = useState("");
  const [checked, setChecked] = useState(false);

  const fail = (e: unknown) => setError(e instanceof Error ? e.message : "Something went wrong.");

  const accept = useCallback((t: string, who: Me) => {
    sessionStorage.setItem(TOKEN_KEY, t);
    setError("");
    setToken(t);
    setMe(who);
    setAnnounce(`Signed in as ${who.name}.`);
  }, []);

  const refuse = useCallback((e: unknown) => {
    sessionStorage.removeItem(TOKEN_KEY);
    setMe(null);
    setError(e instanceof Error ? e.message : "Something went wrong.");
  }, []);

  const signIn = (t: string) => clientApi.me(t).then((who) => accept(t, who), refuse);

  // An access link carries the code after #, which never reaches any server log. Take it, then
  // remove it from the address bar so it isn't kept in the history or shared by accident.
  useEffect(() => {
    const fromLink = tokenFromHash(window.location.hash);
    if (fromLink) history.replaceState(null, "", window.location.pathname + window.location.search);
    const t = fromLink || sessionStorage.getItem(TOKEN_KEY) || "";
    let live = true;
    const check = t ? clientApi.me(t) : Promise.resolve(null);
    check
      .then(
        (who) => live && who && accept(t, who),
        (e: unknown) => live && refuse(e),
      )
      .finally(() => live && setChecked(true));
    return () => {
      live = false;
    };
  }, [accept, refuse]);

  const signOut = () => {
    sessionStorage.removeItem(TOKEN_KEY);
    setToken("");
    setMe(null);
    setAnnounce("Signed out.");
  };

  return (
    <div className="container-x py-10">
      <h1 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">
        Send PDFs and Word files to be fixed
      </h1>
      <p className="mt-3 max-w-2xl text-muted">
        Upload your files, follow them through the queue, and download the fixed versions with a
        plain-language report. A person checks every fixed file before you can download it.
      </p>
      <p role="status" aria-live="polite" className="sr-only">
        {announce}
      </p>
      {error && (
        <p role="alert" className="mt-6 max-w-2xl rounded-card border border-fail/60 bg-fail/10 p-3 text-sm">
          {error}
        </p>
      )}
      {/* room reserved for the form, so the page doesn't jump when it appears */}
      <div className="min-h-[18rem]">
        {!me ? (
          checked && <SignIn onSubmit={(t) => void signIn(t)} />
        ) : (
          <SignedIn
            token={token}
            me={me}
            onSignOut={signOut}
            onError={fail}
            onAnnounce={setAnnounce}
            clearError={() => setError("")}
          />
        )}
      </div>
    </div>
  );
}

function SignIn({ onSubmit }: { onSubmit: (t: string) => void }) {
  const [code, setCode] = useState("");
  return (
    <section aria-labelledby="signin-h" className="card mt-8 max-w-xl p-6">
      <h2 id="signin-h" className="text-xl font-semibold">
        Sign in
      </h2>
      <p className="mt-2 text-sm text-muted">
        Open the access link we sent you, or paste the access code from it here.
      </p>
      <form
        className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end"
        onSubmit={(e) => {
          e.preventDefault();
          if (code.trim()) onSubmit(code.trim());
        }}
      >
        <label className="flex flex-1 flex-col gap-1 text-sm">
          Access code
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="min-h-[44px] rounded-md border border-line bg-surface-2 px-3 py-2 text-text"
          />
        </label>
        <button type="submit" className="btn btn-primary">
          Sign in
        </button>
      </form>
    </section>
  );
}

function SignedIn(props: {
  token: string;
  me: Me;
  onSignOut: () => void;
  onError: (e: unknown) => void;
  onAnnounce: (m: string) => void;
  clearError: () => void;
}) {
  const { token, me, onError, onAnnounce, clearError } = props;
  const [batches, setBatches] = useState<BatchSummary[] | null>(null);
  const [open, setOpen] = useState<BatchDetail | null>(null);
  const batchHeading = useRef<HTMLHeadingElement>(null);
  const focusBatch = useRef(false);

  // Move focus once the batch is on the page. Waiting one animation frame instead could run before
  // React had drawn it on a busy computer, and focus stayed where it was.
  useEffect(() => {
    if (!open || !focusBatch.current) return;
    focusBatch.current = false;
    batchHeading.current?.focus();
  }, [open]);

  const refreshList = useCallback(async () => {
    try {
      setBatches(await clientApi.batches(token));
    } catch (e) {
      onError(e);
    }
  }, [token, onError]);

  const openBatch = useCallback(
    async (id: string, focus = true) => {
      clearError();
      try {
        const next = await clientApi.batch(token, id);
        focusBatch.current = focus;
        setOpen(next);
      } catch (e) {
        onError(e);
      }
    },
    [token, onError, clearError],
  );

  useEffect(() => {
    let live = true;
    clientApi.batches(token).then(
      (b) => live && setBatches(b),
      (e: unknown) => live && onError(e),
    );
    return () => {
      live = false;
    };
  }, [token, onError]);

  // Follow the open batch while files are still moving, and say what changed.
  useEffect(() => {
    if (!open || open.in_progress === 0) return;
    const timer = window.setTimeout(async () => {
      try {
        const next = await clientApi.batch(token, open.id);
        const said = changes(open.files, next.files);
        if (said.length) onAnnounce(said.join(" "));
        setOpen(next);
        if (next.in_progress === 0) void refreshList();
      } catch {
        /* try again on the next tick */
        setOpen({ ...open });
      }
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [open, token, onAnnounce, refreshList]);

  return (
    <>
      <div className="mt-8 flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted">
          Signed in as <span className="font-semibold text-text">{me.name}</span>
        </span>
        <button type="button" className="btn btn-ghost" onClick={props.onSignOut}>
          Sign out
        </button>
      </div>
      {!me.accepting && (
        <p role="alert" className="mt-6 max-w-2xl rounded-card border border-warn/60 bg-warn/10 p-3 text-sm">
          {me.message}
        </p>
      )}
      {me.accepting && (
        <Uploader
          token={token}
          me={me}
          onError={onError}
          onAnnounce={onAnnounce}
          clearError={clearError}
          onDone={async (id) => {
            await refreshList();
            await openBatch(id);
          }}
        />
      )}
      {open && (
        <BatchView
          token={token}
          batch={open}
          headingRef={batchHeading}
          onError={onError}
          onClose={() => setOpen(null)}
        />
      )}
      <section aria-labelledby="batches-h" className="mt-12">
        <h2 id="batches-h" className="text-xl font-semibold">
          Your batches
        </h2>
        {batches === null ? (
          <p className="mt-3 text-sm text-muted">Loading…</p>
        ) : batches.length === 0 ? (
          <p className="mt-3 text-sm text-muted">Nothing sent yet.</p>
        ) : (
          <ul className="mt-4 grid gap-3">
            {batches.map((b) => (
              <li key={b.id} className="card flex flex-wrap items-center justify-between gap-3 p-4">
                <div>
                  <p className="font-semibold">Sent {formatDateTime(b.created_at)}</p>
                  <p className="text-sm text-muted">
                    {b.file_count} file{b.file_count === 1 ? "" : "s"}, {b.ready} ready
                    {b.in_progress ? `, ${b.in_progress} in progress` : ""}.{" "}
                    {b.deleted ? "Deleted." : `Deleted on ${formatDate(b.expires_at)}.`}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-ghost"
                  aria-label={`Open the batch sent ${formatDateTime(b.created_at)}`}
                  onClick={() => void openBatch(b.id)}
                >
                  Open
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function Uploader(props: {
  token: string;
  me: Me;
  onError: (e: unknown) => void;
  onAnnounce: (m: string) => void;
  clearError: () => void;
  onDone: (batchId: string) => Promise<void>;
}) {
  const { token, me, onError, onAnnounce, clearError } = props;
  const inputId = useId();
  const consentId = useId();
  const [consent, setConsent] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState<Sending[]>([]);
  const [skipped, setSkipped] = useState<Skipped[]>([]);
  const L = me.limits;

  const send = async (list: FileList | null) => {
    clearError();
    if (!list || list.length === 0) return;
    if (!consent) {
      onError(new Error("Please tick the box to agree to the upload first."));
      document.getElementById(consentId)?.focus();
      return;
    }
    const files = Array.from(list);
    const wrong = files.filter((f) => !isUploadable(f.name)).map((f) => f.name);
    const ok = files.filter((f) => isUploadable(f.name));
    if (!ok.length) {
      onError(new Error("Only PDF and Word (.docx) files, or a ZIP of them, can be sent."));
      return;
    }
    if (ok.length > L.max_files_per_batch) {
      onError(new Error(`Please send at most ${L.max_files_per_batch} files at a time.`));
      return;
    }
    setBusy(true);
    setSkipped(wrong.map((name) => ({ name, reason: "Not a PDF, Word (.docx) file or ZIP." })));
    const rows: Sending[] = ok.map((f) => ({
      name: f.name,
      size: f.size,
      share: 0,
      state: "sending",
      note: "",
    }));
    setSending(rows);
    const update = (i: number, patch: Partial<Sending>) =>
      setSending((cur) => cur.map((r, j) => (j === i ? { ...r, ...patch } : r)));
    onAnnounce(`Sending ${ok.length} file${ok.length === 1 ? "" : "s"}.`);
    let batchId = "";
    try {
      batchId = (await clientApi.newBatch(token)).id;
    } catch (e) {
      onError(e);
      setBusy(false);
      setSending([]);
      return;
    }
    let added = 0;
    const notes: Skipped[] = [];
    for (const [i, file] of ok.entries()) {
      try {
        const slot = await clientApi.slot(token, batchId, file);
        await putFile(slot.upload_url, file, (share) => update(i, { share }));
        const res = await clientApi.register(token, batchId, slot.upload_key, file.name);
        added += res.files.length;
        notes.push(...res.skipped);
        update(i, {
          share: 1,
          state: "added",
          note: res.files.length > 1 ? `${res.files.length} files added to the queue` : "Added to the queue",
        });
      } catch (e) {
        update(i, { state: "error", note: e instanceof ClientError ? e.message : "The upload stopped." });
      }
    }
    setSkipped((s) => [...s, ...notes]);
    onAnnounce(`${added} file${added === 1 ? "" : "s"} added to the queue.`);
    setBusy(false);
    await props.onDone(batchId);
  };

  return (
    <section aria-labelledby="send-h" className="mt-10">
      <h2 id="send-h" className="text-xl font-semibold">
        Send files
      </h2>
      <ul className="mt-3 max-w-3xl list-disc space-y-1 pl-5 text-sm text-muted">
        <li>
          PDF and Word (.docx) files up to {L.max_file_mb} MB and {L.max_pages} pages each, or a ZIP of them
          up to {L.max_zip_mb} MB. Up to {L.max_files_per_batch} files at a time.
        </li>
        <li>
          For a Word file you get the fixed Word file and a tagged PDF made from it. Older .doc files: please
          save them as .docx first.
        </li>
        <li>
          Your files are deleted {L.retention_days} days after upload, and the originals as soon as a person
          has checked the fixed file. They are never used to train AI models.
        </li>
        <li>Files with a password can&apos;t be opened. Please remove the password first.</li>
      </ul>
      <div className="mt-5 flex items-start gap-3">
        <input
          id={consentId}
          type="checkbox"
          checked={consent}
          onChange={(e) => setConsent(e.target.checked)}
          className="mt-1 h-5 w-5 accent-[var(--color-button)]"
        />
        <label htmlFor={consentId} className="max-w-2xl text-sm">
          I agree to upload these files so they can be fixed, and I am allowed to share them.
        </label>
      </div>
      <label
        htmlFor={inputId}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (!busy) void send(e.dataTransfer.files);
        }}
        className={`mt-5 block cursor-pointer rounded-[6px] border border-dashed bg-surface/80 px-5 py-10 text-center transition-colors duration-200 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent ${
          dragging ? "border-accent" : "border-line hover:border-subtle"
        } ${busy ? "pointer-events-none opacity-70" : ""}`}
      >
        <input
          id={inputId}
          type="file"
          multiple
          accept="application/pdf,.pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,.docx,application/zip,.zip"
          className="sr-only"
          disabled={busy}
          onChange={(e) => {
            void send(e.target.files);
            e.target.value = "";
          }}
        />
        <span className="block text-lg font-semibold">
          {busy ? "Sending…" : "Choose PDFs, Word files or a ZIP, or drop them here"}
        </span>
        <span className="btn btn-primary pointer-events-none mt-5">{busy ? "Working" : "Choose files"}</span>
      </label>
      {sending.length > 0 && (
        <ul aria-label="Uploads" className="mt-5 grid gap-2">
          {sending.map((r, i) => (
            <li key={`${r.name}-${i}`} className="card p-3 text-sm">
              <div className="flex flex-wrap justify-between gap-2">
                <span className="font-semibold break-all">{r.name}</span>
                <span className={r.state === "error" ? "text-fail" : "text-muted"}>
                  {r.state === "sending" ? `${Math.round(r.share * 100)}% of ${formatBytes(r.size)}` : r.note}
                </span>
              </div>
              {r.state === "sending" && (
                <progress
                  className="mt-2 h-2 w-full accent-[var(--color-accent)]"
                  max={1}
                  value={r.share}
                  aria-label={`Upload of ${r.name}`}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {skipped.length > 0 && (
        <div className="mt-4 rounded-card border border-warn/60 bg-warn/10 p-3 text-sm">
          <p className="font-semibold">Not added:</p>
          <ul className="mt-1 list-disc pl-5">
            {skipped.map((s, i) => (
              <li key={`${s.name}-${i}`}>
                <span className="break-all">{s.name}</span>: {s.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function BatchView(props: {
  token: string;
  batch: BatchDetail;
  headingRef: React.RefObject<HTMLHeadingElement | null>;
  onError: (e: unknown) => void;
  onClose: () => void;
}) {
  const { token, batch, onError, onClose, headingRef } = props;
  const go = async (get: () => Promise<{ url: string }>) => {
    try {
      window.location.assign((await get()).url);
    } catch (e) {
      onError(e);
    }
  };
  return (
    <section aria-labelledby="batch-h" className="card mt-10 p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="batch-h" ref={headingRef} tabIndex={-1} className="text-xl font-semibold outline-none">
            Batch sent {formatDateTime(batch.created_at)}
          </h2>
          <p className="mt-1 text-sm text-muted">
            {batch.ready} of {batch.file_count} ready.{" "}
            {batch.deleted
              ? "These files have been deleted."
              : `All files are deleted on ${formatDate(batch.expires_at)}.`}
            {batch.in_progress > 0 && " This page updates by itself."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {batch.ready > 0 && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void go(() => clientApi.archiveLink(token, batch.id))}
            >
              Download all ready files (ZIP)
            </button>
          )}
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Close batch
          </button>
        </div>
      </div>
      <ul className="mt-5 grid gap-3" aria-label="Files in this batch">
        {batch.files.map((f) => (
          <li key={f.id} className="rounded-[6px] border border-line bg-surface-2/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="font-semibold break-all">{f.name}</p>
                <p className="mt-1 text-sm">
                  <span className={`inline-block rounded-full border px-2 py-0.5 ${STATUS_STYLE[f.status]}`}>
                    {statusLine(f)}
                  </span>
                  {f.pages ? (
                    <span className="ml-2 text-muted">
                      {f.pages} page{f.pages === 1 ? "" : "s"}
                    </span>
                  ) : null}
                </p>
              </div>
              {f.status === "ready" && (
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className="btn btn-primary"
                    aria-label={`Download fixed PDF: ${f.name}`}
                    onClick={() => void go(() => clientApi.fileLink(token, f.id, "download"))}
                  >
                    Download fixed PDF
                  </button>
                  {f.word && (
                    <button
                      type="button"
                      className="btn btn-ghost"
                      aria-label={`Download fixed Word file: ${f.name}`}
                      onClick={() => void go(() => clientApi.fileLink(token, f.id, "word"))}
                    >
                      Download fixed Word file
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-ghost"
                    aria-label={`Report: ${f.name}`}
                    onClick={() => void go(() => clientApi.fileLink(token, f.id, "report"))}
                  >
                    Report
                  </button>
                </div>
              )}
            </div>
            {f.report && <ReportSummary report={f.report} />}
          </li>
        ))}
      </ul>
    </section>
  );
}

function ReportSummary({ report }: { report: NonNullable<ClientFile["report"]> }) {
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer font-semibold text-accent">What changed and what to check</summary>
      <div className="mt-3 grid gap-4 md:grid-cols-2">
        <div>
          <h3 className="font-semibold">What we changed</h3>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-muted">
            {report.changes.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
          {report.checks_before !== null && report.checks_after !== null && (
            <p className="mt-2 text-muted">
              Automated checks failing: {report.checks_before} before, {report.checks_after} now.
              {report.looks_the_same && !report.word && " Every page looks exactly as before."}
            </p>
          )}
          {report.word && (
            <p className="mt-2 text-muted">
              Word checks: {report.word.before.error ?? 0} error(s) before, {report.word.after.error ?? 0}{" "}
              now.
              {report.word.left.length > 0 &&
                ` ${report.word.left.length} thing(s) are left for the author to change in Word; see the report.`}
            </p>
          )}
        </div>
        <div>
          <h3 className="font-semibold">What a person still has to check</h3>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-muted">
            {report.still_to_check.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </div>
      </div>
      <p className="mt-3 text-muted">{report.disclaimer}</p>
    </details>
  );
}
