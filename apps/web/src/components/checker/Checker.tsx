"use client";

import { lazy, Suspense, useCallback, useEffect, useId, useRef, useState } from "react";

import { useMotionPref } from "@/components/motion/MotionProvider";
import type { Report, ReportError } from "@/lib/checker/types";
import type { WorkerIn, WorkerOut } from "@/lib/checker/worker";

import { StatusIcon } from "./StatusIcon";

// The results UI (and the motion library it uses) loads only once a check starts. React.lazy
// instead of next/dynamic keeps Next's server-side loading helpers out of the landing bundle.
const loadCheckList = () => import("./CheckList");
const loadScoreCounter = () => import("./ScoreCounter");
const CheckList = lazy(() => loadCheckList().then((m) => ({ default: m.CheckList })));
const ScoreCounter = lazy(() => loadScoreCounter().then((m) => ({ default: m.ScoreCounter })));

type Phase = "idle" | "reading" | "done" | "error";

function isErr(r: Report | ReportError): r is ReportError {
  return "error" in r;
}

const STALL_MS = 60_000;
const STALLED =
  "This file took more than a minute without progress, so the checker stopped to keep this tab responsive. " +
  "It may be very large or built in an unusual way.";

export function Checker({ id = "check" }: { id?: string }) {
  const inputId = useId();
  const [phase, setPhase] = useState<Phase>("idle");
  const [status, setStatus] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [fileName, setFileName] = useState("");
  const [dragging, setDragging] = useState(false);
  const workerRef = useRef<Worker | null>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const zoneRef = useRef<HTMLLabelElement>(null);
  const glowRef = useRef<HTMLDivElement>(null);
  const { reduce } = useMotionPref();

  useEffect(() => () => workerRef.current?.terminate(), []);

  const run = useCallback(async (bytes: ArrayBuffer, name: string) => {
    workerRef.current?.terminate();
    // Fetch the results UI while the file is being read, so it is ready when the result is.
    void loadCheckList();
    void loadScoreCounter();
    setFileName(name);
    setReport(null);
    setError("");
    setPhase("reading");
    setStatus(`Opening ${name} on this device…`);
    const worker = new Worker(new URL("../../lib/checker/worker.ts", import.meta.url), { type: "module" });
    workerRef.current = worker;
    // A file built to make the reader spin would hold this tab's worker forever. If a minute
    // passes with no progress, stop the worker and say so.
    let stall: ReturnType<typeof setTimeout> | undefined;
    const watch = () => {
      clearTimeout(stall);
      stall = setTimeout(() => {
        worker.terminate();
        if (workerRef.current === worker) workerRef.current = null;
        setError(STALLED);
        setPhase("error");
        setStatus("The file could not be checked.");
      }, STALL_MS);
    };
    watch();
    worker.onmessage = (e: MessageEvent<WorkerOut>) => {
      const msg = e.data;
      // pdf.js also talks on this channel (it starts its own message handler when loaded in a
      // worker), so ignore anything that isn't ours.
      if (!msg || (msg.type !== "progress" && msg.type !== "result")) return;
      watch();
      if (msg.type === "progress") {
        setStatus(
          msg.phase === "pages"
            ? `Reading page ${msg.done} of ${msg.total}…`
            : "Checking the tags, fonts and settings…",
        );
        return;
      }
      clearTimeout(stall);
      worker.terminate();
      workerRef.current = null;
      if (isErr(msg.result)) {
        if (msg.result.debug) console.warn("PDF checker:", msg.result.debug);
        setError(msg.result.message);
        setPhase("error");
        setStatus("The file could not be checked.");
        return;
      }
      const r = msg.result;
      setReport(r);
      setPhase("done");
      setStatus(
        `Done. ${r.score === null ? "No score" : `Score ${r.score} out of 100`}: ${r.grade}. ${r.counts.fail} problems, ${r.counts.warn} to check, ${r.counts.unknown} could not be checked, ${r.counts.pass} passed.`,
      );
      requestAnimationFrame(() => resultHeading.current?.focus({ preventScroll: false }));
    };
    worker.onerror = () => {
      clearTimeout(stall);
      setError("The checker stopped unexpectedly. Try again, or try a smaller file.");
      setPhase("error");
      setStatus("The file could not be checked.");
    };
    worker.postMessage({ type: "check", bytes, base: window.location.origin } satisfies WorkerIn, [bytes]);
  }, []);

  const onFiles = useCallback(
    async (files: FileList | null) => {
      const f = files?.[0];
      if (!f) return;
      if (!/\.pdf$/i.test(f.name) && f.type !== "application/pdf") {
        setError("That file is not a PDF. Choose a file that ends in .pdf.");
        setPhase("error");
        return;
      }
      await run(await f.arrayBuffer(), f.name);
    },
    [run],
  );

  const trySample = useCallback(
    async (kind: "good" | "bad") => {
      const [PDFLib, samples] = await Promise.all([import("pdf-lib"), import("@/lib/checker/samples")]);
      const bytes = await (kind === "good" ? samples.good(PDFLib) : samples.bad(PDFLib));
      await run(
        bytes.slice().buffer,
        kind === "good" ? "sample-tagged-report.pdf" : "sample-untagged-report.pdf",
      );
    },
    [run],
  );

  const onPointerMove = (e: React.PointerEvent) => {
    if (reduce || e.pointerType !== "mouse" || !zoneRef.current || !glowRef.current) return;
    const r = zoneRef.current.getBoundingClientRect();
    glowRef.current.style.transform = `translate(${e.clientX - r.left - 160}px, ${e.clientY - r.top - 160}px)`;
  };

  const download = async () => {
    if (!report) return;
    const { reportHtml } = await import("@/lib/checker/report");
    const blob = new Blob([reportHtml(report, fileName, new Date())], { type: "text/html" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = fileName.replace(/\.pdf$/i, "") + "-accessibility-report.html";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const printReport = async () => {
    if (!report) return;
    const { reportHtml } = await import("@/lib/checker/report");
    const w = window.open("", "_blank");
    if (!w) return;
    w.document.write(reportHtml(report, fileName, new Date()));
    w.document.close();
    w.focus();
    w.print();
  };

  const reset = () => {
    setPhase("idle");
    setReport(null);
    setError("");
    setStatus("");
  };

  const busy = phase === "reading";
  const fails = report?.checks.filter((c) => c.status === "fail") ?? [];
  const warns = report?.checks.filter((c) => c.status === "warn" || c.status === "unknown") ?? [];
  const passes = report?.checks.filter((c) => c.status === "pass") ?? [];
  const nas = report?.checks.filter((c) => c.status === "na") ?? [];

  return (
    <div id={id} className="scroll-mt-24">
      <label
        ref={zoneRef}
        htmlFor={inputId}
        onPointerMove={onPointerMove}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void onFiles(e.dataTransfer.files);
        }}
        className={`group relative block cursor-pointer overflow-hidden rounded-[12px] border border-dashed bg-surface/80 px-5 py-10 text-center transition-colors duration-200 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent sm:px-8 sm:py-14 ${
          dragging ? "border-accent" : "border-line hover:border-subtle"
        } ${busy ? "pointer-events-none" : ""}`}
      >
        <div
          ref={glowRef}
          aria-hidden="true"
          className="glow pointer-events-none absolute top-0 left-0 h-80 w-80 opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        />
        {busy && (
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
            <div className="scan-line h-full w-full bg-gradient-to-b from-transparent via-accent/15 to-transparent" />
          </div>
        )}
        <input
          id={inputId}
          type="file"
          accept="application/pdf,.pdf"
          className="sr-only"
          disabled={busy}
          onChange={(e) => {
            void onFiles(e.target.files);
            e.target.value = "";
          }}
        />
        <svg
          aria-hidden="true"
          width="40"
          height="40"
          viewBox="0 0 24 24"
          fill="none"
          className="mx-auto mb-4 text-accent"
        >
          <path
            d="M12 16V4m0 0l-4 4m4-4l4 4"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
          />
        </svg>
        <span className="block text-lg font-semibold">
          {busy ? "Checking…" : "Choose a PDF or drop it here"}
        </span>
        <span className="mt-2 block text-sm text-muted">
          The file is read on this device and never uploaded. Up to 100 MB; the first 150 pages are read in
          full.
        </span>
        <span className="btn btn-primary pointer-events-none mt-6">{busy ? "Working" : "Choose a PDF"}</span>
      </label>

      <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted">No PDF at hand?</span>
        <button
          type="button"
          className="btn btn-ghost"
          disabled={busy}
          onClick={() => void trySample("good")}
        >
          Try a tagged sample
        </button>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => void trySample("bad")}>
          Try a broken sample
        </button>
      </div>

      <p role="status" aria-live="polite" className="mt-4 min-h-6 font-mono text-sm text-muted">
        {status}
      </p>

      {phase === "error" && (
        <div role="alert" className="card mt-4 flex items-start gap-3 border-fail/40 p-4">
          <StatusIcon status="fail" className="mt-0.5 shrink-0" />
          <p>
            <strong>Could not check this file. </strong>
            {error}
          </p>
        </div>
      )}

      {report && phase === "done" && (
        <section aria-labelledby={`${id}-result`} className="mt-8">
          <div className="card grid gap-6 p-5 sm:p-8 md:grid-cols-[auto_1fr] md:items-end">
            <div>
              <h3
                id={`${id}-result`}
                ref={resultHeading}
                tabIndex={-1}
                className="text-sm font-medium text-muted outline-none"
              >
                Result for <span className="break-all text-text">{fileName}</span>
              </h3>
              {report.score === null ? (
                <p className="mt-3 flex items-baseline gap-3">
                  <span
                    className="font-mono text-7xl leading-none font-semibold sm:text-8xl"
                    aria-hidden="true"
                  >
                    –
                  </span>
                  <span className="sr-only">No score.</span>
                </p>
              ) : (
                <p className="mt-3 flex items-baseline gap-3">
                  <Suspense
                    fallback={
                      <span
                        aria-hidden="true"
                        className="font-mono text-7xl leading-none font-semibold tabular-nums sm:text-8xl"
                      >
                        {report.score}
                      </span>
                    }
                  >
                    <ScoreCounter value={report.score} />
                  </Suspense>
                  <span className="text-muted">/ 100</span>
                  <span className="sr-only">
                    Score {report.score} out of 100. {report.grade}.
                  </span>
                </p>
              )}
              <p className="mt-2 text-lg">{report.grade}</p>
              {report.counts.unknown > 0 && (
                <p className="mt-2 max-w-prose text-sm text-muted">
                  {report.counts.unknown} {report.counts.unknown === 1 ? "check" : "checks"} could not run on
                  this file, so {report.coverage}% of what we look for was checked.{" "}
                  {report.score === null
                    ? "That is too little for an honest score."
                    : "They count as not passed, so the score can only be lower than the real one, never higher."}{" "}
                  They are listed under Worth checking.
                </p>
              )}
            </div>
            <ul className="grid grid-cols-2 gap-3 text-sm" aria-label="Summary">
              {(
                [
                  ["fail", "Problems", report.counts.fail],
                  ["warn", "To check", report.counts.warn + report.counts.unknown],
                  ["pass", "Passed", report.counts.pass],
                  ["na", "Not applicable", report.counts.na],
                ] as const
              ).map(([s, word, n]) => (
                <li key={s} className="rounded-[10px] border border-line p-3">
                  <span className="flex items-center gap-2 text-muted">
                    <StatusIcon status={s} className="shrink-0" /> {word}
                  </span>
                  <span className="mt-1 block font-mono text-2xl tabular-nums">{n}</span>
                </li>
              ))}
            </ul>
          </div>
          <p className="mt-3 text-xs text-muted">
            {report.pages} page(s) · checked in {(report.ms / 1000).toFixed(1)} s on this device
            {report.scanned < report.pages
              ? ` · first ${report.scanned} pages read for text and pictures`
              : ""}
          </p>
          <div className="mt-5 flex flex-wrap gap-3">
            <button type="button" className="btn btn-primary" onClick={() => void download()}>
              Download report (HTML)
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => void printReport()}>
              Print or save as PDF
            </button>
            <button type="button" className="btn btn-ghost" onClick={reset}>
              Check another file
            </button>
          </div>
          <Suspense fallback={null}>
            <CheckList title="Problems" checks={fails} />
            <CheckList title="Worth checking" checks={warns} startIndex={fails.length} />
            <CheckList title="Passed" checks={passes} startIndex={fails.length + warns.length} />
            {nas.length > 0 && (
              <details className="mt-8">
                <summary className="min-h-11 cursor-pointer py-2 text-sm text-muted">
                  Not applicable to this file ({nas.length})
                </summary>
                <CheckList title="Not applicable" checks={nas} />
              </details>
            )}
          </Suspense>
        </section>
      )}
    </div>
  );
}
