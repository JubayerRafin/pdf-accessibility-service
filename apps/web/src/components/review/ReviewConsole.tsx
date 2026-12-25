"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ReviewError, reviewApi } from "@/lib/review/api";
import { Attention } from "./Attention";
import { SamePictures, type CopyDescription } from "./SamePictures";
import { ReadAloud } from "./ReadAloud";
import { JoinBlock, SplitBlock, roleMenuId, type SplitActions } from "./SplitBlock";
import { WordReview } from "./WordReview";
import {
  ROLE_LABEL,
  allowedRoles,
  figureWarnings,
  headingProblems,
  mayHoldTwoParts,
  move,
  overlayBox,
} from "@/lib/review/geometry";
import type {
  AttentionItem,
  Block,
  FormEdits,
  FormField,
  FormPlan,
  PagePlan,
  PlanEdits,
  QueueItem,
  Repair,
  RepairEdits,
  RepairItem,
  ReviewPayload,
  Role,
  SamePicture,
  WordEdits,
} from "@/lib/review/types";

// The steps follow PAVE 2.0's guided order: regions, reading order, heading levels, document
// settings, then lists and figures, so each screen asks one kind of question.
// Form fields come last, just before approval, and only for files that have them.
const STEPS = [
  "Regions",
  "Reading order",
  "Headings",
  "Document",
  "Figures",
  "Form fields",
  "Check and approve",
] as const;
type Step = (typeof STEPS)[number];

const ROLE_COLOR: Record<Role, string> = {
  heading: "border-accent bg-accent/15",
  paragraph: "border-primary bg-primary/10",
  list_item: "border-pass bg-pass/10",
  caption: "border-warn bg-warn/10",
  figure: "border-fail bg-fail/10",
  table: "border-accent bg-accent/5",
  artifact: "border-subtle border-dashed bg-transparent",
};

const TOKEN_KEY = "review-token";

export function ReviewConsole() {
  const [token, setToken] = useState(() =>
    typeof window === "undefined" ? "" : (sessionStorage.getItem(TOKEN_KEY) ?? ""),
  );
  const [queue, setQueue] = useState<QueueItem[] | null>(null);
  const [attention, setAttention] = useState<AttentionItem[] | null>(null);
  const [data, setData] = useState<ReviewPayload | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  const fail = (e: unknown) => setError(e instanceof Error ? e.message : "Something went wrong.");

  const loadQueue = useCallback(async (t: string) => {
    setError("");
    try {
      setQueue(await reviewApi.queue(t));
      sessionStorage.setItem(TOKEN_KEY, t);
      setAttention(await reviewApi.attention(t).catch(() => null));
    } catch (e) {
      fail(e);
    }
  }, []);

  const open = async (id: string) => {
    setError("");
    try {
      setData(await reviewApi.job(token, id));
      setStatus("File opened.");
    } catch (e) {
      fail(e);
    }
  };

  return (
    <div className="container-x py-10">
      <h1 className="text-3xl font-semibold tracking-tight">Review console</h1>
      <p className="mt-2 max-w-2xl text-muted">
        Every fixed file waits here for a person. Check each step, correct what the engine got wrong, then
        approve. Edits are written into the file again from the untouched original.
      </p>
      <p role="status" aria-live="polite" className="sr-only">
        {status}
      </p>
      {error && (
        <p role="alert" className="mt-4 rounded-card border border-fail/60 bg-fail/10 p-3 text-sm">
          {error}
        </p>
      )}
      {!data ? (
        <>
          <Queue token={token} setToken={setToken} queue={queue} onLoad={loadQueue} onOpen={open} />
          <Attention items={attention} />
        </>
      ) : (
        <FileReview
          token={token}
          data={data}
          onChange={(d, msg) => {
            setData(d);
            setStatus(msg);
            setError("");
          }}
          onError={fail}
          onClose={() => {
            setData(null);
            void loadQueue(token);
          }}
        />
      )}
    </div>
  );
}

function Queue(props: {
  token: string;
  setToken: (t: string) => void;
  queue: QueueItem[] | null;
  onLoad: (t: string) => void;
  onOpen: (id: string) => void;
}) {
  return (
    <section aria-labelledby="queue-h" className="mt-8">
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          props.onLoad(props.token);
        }}
      >
        <label className="flex flex-col gap-1 text-sm">
          Reviewer token
          <input
            type="password"
            autoComplete="current-password"
            value={props.token}
            onChange={(e) => props.setToken(e.target.value)}
            suppressHydrationWarning
            className="w-72 rounded-md border border-line bg-surface px-3 py-2 text-text"
          />
        </label>
        <button type="submit" className="rounded-md bg-button px-4 py-2 font-semibold text-white">
          Show waiting files
        </button>
      </form>
      <h2 id="queue-h" className="mt-8 text-xl font-semibold">
        Waiting for review
      </h2>
      {props.queue === null ? (
        <p className="mt-2 text-muted">Enter the token to see the queue.</p>
      ) : props.queue.length === 0 ? (
        <p className="mt-2 text-muted">Nothing is waiting.</p>
      ) : (
        <ul className="mt-3 divide-y divide-line rounded-card border border-line">
          {props.queue.map((q) => (
            <li key={q.id} className="flex flex-wrap items-center justify-between gap-3 p-3">
              <span>
                <span className="font-mono text-sm">{q.id.slice(0, 8)}</span>
                {q.file_name ? <span className="break-all"> · {q.file_name}</span> : null} · {q.pages ?? "?"}{" "}
                page(s) · {q.tagged ? `${q.open_items} item(s) to check` : "settings fixes only"}
              </span>
              <button
                type="button"
                className="rounded-md border border-line px-3 py-1.5 hover:border-primary"
                onClick={() => props.onOpen(q.id)}
                aria-label={`Review file ${q.id.slice(0, 8)}`}
              >
                Review
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function FileReview(props: {
  token: string;
  data: ReviewPayload;
  onChange: (d: ReviewPayload, message: string) => void;
  onError: (e: unknown) => void;
  onClose: () => void;
}) {
  const { data, token } = props;
  const [step, setStep] = useState<Step>("Regions");
  const [pageIndex, setPageIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const plan = data.plan;
  const page = plan?.pages[pageIndex];

  useEffect(() => heading.current?.focus(), [step]);

  const save = async (edits: PlanEdits, message: string) => {
    setBusy(true);
    try {
      props.onChange(await reviewApi.edit(token, data.job.id, edits), message);
    } catch (e) {
      props.onError(e);
    } finally {
      setBusy(false);
    }
  };

  const splitActions: SplitActions = {
    token,
    jobId: data.job.id,
    busy,
    onError: props.onError,
    split: async (request) => {
      setBusy(true);
      try {
        const fresh = await reviewApi.split(token, data.job.id, request);
        props.onChange(fresh, `Split in two. The first part is now a ${request.role}.`);
        return fresh;
      } catch (e) {
        props.onError(e);
        return null;
      } finally {
        setBusy(false);
      }
    },
    join: async (block) => {
      setBusy(true);
      try {
        props.onChange(
          await reviewApi.edit(token, data.job.id, { join: [block] }),
          "The two parts are one again.",
        );
        return true;
      } catch (e) {
        props.onError(e);
        return false;
      } finally {
        setBusy(false);
      }
    },
  };

  const saveForms = async (edits: FormEdits, message: string) => {
    setBusy(true);
    try {
      props.onChange(await reviewApi.editForms(token, data.job.id, edits), message);
    } catch (e) {
      props.onError(e);
    } finally {
      setBusy(false);
    }
  };
  const copyDescription: CopyDescription = async (sourceJob, picture, targets) => {
    setBusy(true);
    try {
      const res = await reviewApi.copyDescription(token, sourceJob, picture, targets);
      const fresh = sourceJob === data.job.id ? res.review : await reviewApi.job(token, data.job.id);
      const n = res.copied.length;
      const left = res.skipped.length ? ` Left as they were: ${res.skipped.join("; ")}.` : "";
      props.onChange(fresh, `Description used for ${n} ${n === 1 ? "copy" : "copies"}.${left}`);
    } catch (e) {
      props.onError(e);
    } finally {
      setBusy(false);
    }
  };
  const same = new Map((data.same_pictures ?? []).map((p) => [p.id, p]));
  const pictureProps = { token, jobId: data.job.id, same, busy, copy: copyDescription };

  const forms = data.forms?.fields.length ? data.forms : null;
  const steps = STEPS.filter((s) => s !== "Form fields" || forms);
  const saveWord = async (edits: WordEdits, message: string) => {
    setBusy(true);
    try {
      props.onChange(await reviewApi.editWord(token, data.job.id, edits), message);
    } catch (e) {
      props.onError(e);
    } finally {
      setBusy(false);
    }
  };
  const word = data.word ? (
    <WordReview token={token} jobId={data.job.id} word={data.word} busy={busy} save={saveWord} />
  ) : null;

  if (!plan && data.repair) {
    const saveRepair = async (edits: RepairEdits, message: string) => {
      setBusy(true);
      try {
        props.onChange(await reviewApi.editRepair(token, data.job.id, edits), message);
      } catch (e) {
        props.onError(e);
      } finally {
        setBusy(false);
      }
    };
    return (
      <section aria-labelledby="file-h" className="mt-8 space-y-6">
        <h2 id="file-h" ref={heading} tabIndex={-1} className="text-xl font-semibold">
          {fileLabel(data)}: {data.word ? "made from a Word file" : "existing tags repaired"}
        </h2>
        {word}
        <RepairSummary repair={data.repair} busy={busy} save={saveRepair} pictures={pictureProps} />
        {forms && <FormFields forms={forms} busy={busy} save={saveForms} />}
        <Decision
          {...props}
          openItems={data.open_items}
          save={(edits, message) => saveRepair({ confirm_all: edits.confirm_all }, message)}
        />
      </section>
    );
  }

  if (!plan) {
    return (
      <section className="mt-8 space-y-6">
        <h2 className="text-xl font-semibold break-all">{fileLabel(data)}</h2>
        {word}
        {!data.repair && !forms && !data.word && (
          <p className="max-w-2xl">
            This file was not tagged (it may be a scan that could not be read), so releasing it gives the
            client a file a screen reader still can&apos;t use. The client&apos;s report says so. Usually the
            better choice is not to release it and to contact the client.
          </p>
        )}
        {!data.repair && forms && (
          <p>This file was not tagged here (it may be a scan, or its tags were kept).</p>
        )}
        {forms && <FormFields forms={forms} busy={busy} save={saveForms} />}
        <Decision {...props} openItems={data.open_items} />
      </section>
    );
  }

  return (
    <section aria-labelledby="file-h" className="mt-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="file-h" className="text-xl font-semibold break-all">
          {fileLabel(data)}
        </h2>
        <button type="button" onClick={props.onClose} className="text-sm text-muted underline">
          Back to the queue
        </button>
      </div>
      {word && <div className="mt-4">{word}</div>}
      <nav aria-label="Review steps" className="mt-4">
        <ol className="flex flex-wrap gap-2">
          {steps.map((s, i) => (
            <li key={s}>
              <button
                type="button"
                aria-current={s === step ? "step" : undefined}
                onClick={() => setStep(s)}
                className={`rounded-full border px-3 py-1.5 text-sm ${
                  s === step ? "border-accent bg-accent/15 text-text" : "border-line text-muted"
                }`}
              >
                {i + 1}. {s}
              </button>
            </li>
          ))}
        </ol>
      </nav>
      {plan.pages.length > 1 &&
        step !== "Document" &&
        step !== "Form fields" &&
        step !== "Check and approve" && (
          <label className="mt-4 flex items-center gap-2 text-sm">
            Page
            <select
              value={pageIndex}
              onChange={(e) => setPageIndex(Number(e.target.value))}
              className="rounded-md border border-line bg-surface px-2 py-1"
            >
              {plan.pages.map((p) => (
                <option key={p.index} value={p.index}>
                  {p.index + 1}
                  {p.flags.length ? " (check)" : ""}
                </option>
              ))}
            </select>
          </label>
        )}
      <h3 ref={heading} tabIndex={-1} className="mt-6 text-lg font-semibold outline-none">
        Step {steps.indexOf(step) + 1}: {step}
      </h3>
      <div className="mt-3" aria-busy={busy}>
        {step === "Regions" && page && (
          <Regions token={token} id={data.job.id} page={page} save={save} split={splitActions} />
        )}
        {step === "Reading order" && page && (
          <Order key={page.order.join()} token={token} id={data.job.id} page={page} save={save} />
        )}
        {step === "Headings" && <Headings pages={plan.pages} save={save} />}
        {step === "Document" && <DocumentStep title={plan.title} lang={plan.lang} save={save} />}
        {step === "Figures" && page && (
          <Figures token={token} id={data.job.id} page={page} save={save} pictures={pictureProps} />
        )}
        {step === "Form fields" && forms && <FormFields forms={forms} busy={busy} save={saveForms} />}
        {step === "Check and approve" && <Decision {...props} openItems={data.open_items} save={save} />}
      </div>
    </section>
  );
}

type Save = (edits: PlanEdits, message: string) => Promise<void>;

/** What a picture editor needs to offer the description of a copy (ADR 18). */
interface PictureProps {
  token: string;
  jobId: string;
  same: Map<string, SamePicture>;
  busy: boolean;
  copy: CopyDescription;
}

/** The client's file name when there is one, otherwise the short job number. */
function fileLabel(data: ReviewPayload): string {
  return data.job.file_name
    ? `${data.job.file_name} (${data.job.id.slice(0, 8)})`
    : `File ${data.job.id.slice(0, 8)}`;
}

function PageImage(props: { token: string; id: string; page: PagePlan; children?: React.ReactNode }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let url = "";
    reviewApi
      .pageImage(props.token, props.id, props.page.index + 1, "fixed")
      .then((u) => setSrc((url = u)))
      .catch(() => setSrc(""));
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [props.token, props.id, props.page.index]);
  return (
    // self-start: beside a longer list a grid stretches this frame, and the boxes would leave the picture
    <div className="relative w-full self-start max-w-xl overflow-hidden rounded-card border border-line bg-white">
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element -- a blob URL from the engine
        <img src={src} alt={`Page ${props.page.index + 1} of the fixed file`} className="block w-full" />
      ) : (
        <div style={{ aspectRatio: `${props.page.width} / ${props.page.height}` }} />
      )}
      <div aria-hidden="true">{props.children}</div>
    </div>
  );
}

function Regions(props: { token: string; id: string; page: PagePlan; save: Save; split: SplitActions }) {
  const { page } = props;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <PageImage token={props.token} id={props.id} page={page}>
        {page.blocks.map((b) => (
          <span
            key={b.id}
            className={`absolute border ${ROLE_COLOR[b.role]}`}
            style={overlayBox(b, page)}
            title={`${b.id}: ${ROLE_LABEL[b.role]}`}
          />
        ))}
      </PageImage>
      <div>
        <p className="text-sm text-muted">
          What is each part of the page? Running headers, footers and page numbers should be decoration. If a
          heading is joined to the text below it, choose Split.
        </p>
        <ul className="mt-3 space-y-2">
          {page.blocks.map((b) => (
            <li key={b.id} className="rounded-md border border-line p-2">
              <label className="flex flex-wrap items-center gap-2 text-sm">
                <span className="min-w-0 flex-1 truncate">
                  {b.needs_review && !b.confirmed && <span className="text-warn">Check: </span>}
                  {b.role === "figure" ? `(picture) ${b.text}` : b.text || "(picture)"}
                </span>
                <select
                  value={b.role}
                  id={roleMenuId(b.id)}
                  aria-label={`Role of “${(b.text || b.id).slice(0, 40)}”`}
                  onChange={(e) =>
                    void props.save(
                      { blocks: [{ id: b.id, role: e.target.value as Role, confirmed: true }] },
                      `Now ${ROLE_LABEL[e.target.value as Role]}.`,
                    )
                  }
                  className="rounded-md border border-line bg-surface px-2 py-1"
                >
                  {allowedRoles(b).map((r) => (
                    <option key={r} value={r}>
                      {ROLE_LABEL[r]}
                    </option>
                  ))}
                </select>
              </label>
              <FigureWarnings block={b} page={page} />
              {b.role === "table" && b.table && <TableHeaders block={b} save={props.save} />}
              <JoinBlock block={b} actions={props.split} />
              {mayHoldTwoParts(b) && <SplitBlock block={b} actions={props.split} />}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function Order(props: { token: string; id: string; page: PagePlan; save: Save }) {
  const { page } = props;
  const [order, setOrder] = useState(page.order);
  const byId = useMemo(() => new Map(page.blocks.map((b) => [b.id, b])), [page.blocks]);
  const changed = order.join() !== page.order.join();
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <PageImage token={props.token} id={props.id} page={page}>
        {order.map((id, n) => {
          const b = byId.get(id);
          if (!b) return null;
          return (
            <span
              key={id}
              className="absolute flex items-start justify-start border border-accent/70"
              style={overlayBox(b, page)}
            >
              <span className="rounded-br bg-accent px-1 text-xs font-bold text-bg">{n + 1}</span>
            </span>
          );
        })}
      </PageImage>
      <div>
        <p className="text-sm text-muted">
          This is the order a screen reader reads the page.
          {page.order_agreement !== null &&
            ` Layout and file order agree ${Math.round(((page.order_agreement + 1) / 2) * 100)}%.`}
          {page.flags.includes("order_check_failed") && " The AI reading check flagged this page."}
        </p>
        <ol className="mt-3 space-y-2">
          {order.map((id, n) => {
            const b = byId.get(id)!;
            const label = (b.text || "picture").slice(0, 40);
            return (
              <li key={id} className="flex items-center gap-2 rounded-md border border-line p-2 text-sm">
                <span className="w-6 text-right font-mono text-muted">{n + 1}</span>
                <span className="min-w-0 flex-1 truncate">{b.text || "(picture)"}</span>
                <button
                  type="button"
                  disabled={n === 0}
                  onClick={() => setOrder(move(order, id, -1))}
                  aria-label={`Move “${label}” earlier`}
                  className="rounded border border-line px-2 disabled:opacity-40"
                >
                  ↑
                </button>
                <button
                  type="button"
                  disabled={n === order.length - 1}
                  onClick={() => setOrder(move(order, id, 1))}
                  aria-label={`Move “${label}” later`}
                  className="rounded border border-line px-2 disabled:opacity-40"
                >
                  ↓
                </button>
              </li>
            );
          })}
        </ol>
        <button
          type="button"
          disabled={!changed}
          onClick={() => void props.save({ order: { [page.index]: order } }, "Reading order saved.")}
          className="mt-4 rounded-md bg-button px-4 py-2 font-semibold text-white disabled:opacity-40"
        >
          Save reading order
        </button>
      </div>
    </div>
  );
}

function Headings(props: { pages: PagePlan[]; save: Save }) {
  const heads: Block[] = props.pages.flatMap((p) => {
    const by = new Map(p.blocks.map((b) => [b.id, b]));
    return p.order.map((id) => by.get(id)!).filter((b) => b.role === "heading");
  });
  const problems = headingProblems(heads.map((h) => h.level ?? 1));
  if (!heads.length) return <p className="text-muted">No headings were found. Mark some in step 1.</p>;
  return (
    <div>
      <p className="text-sm text-muted">Each heading level should match the document outline.</p>
      {problems.length > 0 && (
        <ul className="mt-2 text-sm text-warn">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      <ul className="mt-3 space-y-2">
        {heads.map((h) => (
          <li
            key={h.id}
            className="flex items-center gap-3 rounded-md border border-line p-2"
            style={{ paddingLeft: `${(h.level ?? 1) * 0.75}rem` }}
          >
            <label className="flex flex-1 items-center gap-3 text-sm">
              <span className="min-w-0 flex-1 truncate">{h.text}</span>
              <select
                value={h.level ?? 1}
                aria-label={`Level of “${h.text.slice(0, 40)}”`}
                onChange={(e) =>
                  void props.save(
                    { blocks: [{ id: h.id, level: Number(e.target.value), confirmed: true }] },
                    `Now heading level ${e.target.value}.`,
                  )
                }
                className="rounded-md border border-line bg-surface px-2 py-1"
              >
                {[1, 2, 3, 4, 5, 6].map((l) => (
                  <option key={l} value={l}>
                    H{l}
                  </option>
                ))}
              </select>
            </label>
          </li>
        ))}
      </ul>
    </div>
  );
}

function DocumentStep(props: { title: string; lang: string; save: Save }) {
  const [title, setTitle] = useState(props.title);
  const [lang, setLang] = useState(props.lang);
  return (
    <form
      className="flex max-w-xl flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void props.save({ title, lang }, "Title and language saved.");
      }}
    >
      <p className="text-sm text-muted">
        Leave a field empty to keep what the engine set (from the file or its first line).
      </p>
      <label className="flex flex-col gap-1 text-sm">
        Document title
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="rounded-md border border-line bg-surface px-3 py-2"
        />
      </label>
      <label className="flex flex-col gap-1 text-sm">
        Language (for example en or en-US)
        <input
          value={lang}
          onChange={(e) => setLang(e.target.value)}
          className="w-40 rounded-md border border-line bg-surface px-3 py-2"
        />
      </label>
      <button type="submit" className="self-start rounded-md bg-button px-4 py-2 font-semibold text-white">
        Save document settings
      </button>
    </form>
  );
}

function Figures(props: { token: string; id: string; page: PagePlan; save: Save; pictures: PictureProps }) {
  const figures = props.page.blocks.filter((b) => b.role === "figure");
  if (!figures.length) return <p className="text-muted">No figures on this page.</p>;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <PageImage token={props.token} id={props.id} page={props.page}>
        {figures.map((b) => (
          <span key={b.id} className="absolute border-2 border-fail" style={overlayBox(b, props.page)} />
        ))}
      </PageImage>
      <ul className="space-y-4">
        {figures.map((b, n) => (
          <FigureEditor
            key={b.id + b.alt + b.flags.join()}
            block={b}
            page={props.page}
            n={n + 1}
            save={props.save}
            pictures={props.pictures}
          />
        ))}
      </ul>
    </div>
  );
}

/** Warns when a figure covers much of the page or holds text, so body text can't hide in it. */
/** Which rows and column of a table are headers. Screen readers announce them with each cell,
 * so a wrong guess makes the whole table hard to follow. */
function TableHeaders(props: { block: Block; save: Save }) {
  const t = props.block.table!;
  const max = Math.min(5, t.rows - 1);
  const first = t.cells
    .filter((c) => c.row < Math.max(1, t.header_rows))
    .map((c) => c.text)
    .filter(Boolean)
    .join(" | ");
  return (
    <div className="mt-2 flex flex-wrap items-center gap-3 text-sm">
      <span className="text-muted">
        {t.rows} rows by {t.cols} columns{t.continues ? `, continues ${t.continues}` : ""}. Top:{" "}
        {first.slice(0, 80)}
      </span>
      <label className="flex items-center gap-1">
        Header rows
        <select
          value={t.header_rows}
          onChange={(e) =>
            void props.save(
              { blocks: [{ id: props.block.id, header_rows: Number(e.target.value), confirmed: true }] },
              `Header rows: ${e.target.value}.`,
            )
          }
          className="rounded-md border border-line bg-surface px-2 py-1"
        >
          {Array.from({ length: max + 1 }, (_, i) => (
            <option key={i} value={i}>
              {i}
            </option>
          ))}
        </select>
      </label>
      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          checked={t.row_headers}
          onChange={(e) =>
            void props.save(
              { blocks: [{ id: props.block.id, row_headers: e.target.checked, confirmed: true }] },
              e.target.checked ? "First column is headers." : "First column is data.",
            )
          }
        />
        First column is headers
      </label>
    </div>
  );
}

function FigureWarnings(props: { block: Block; page: PagePlan }) {
  const warnings = figureWarnings(props.block, props.page);
  if (!warnings.length) return null;
  return (
    <ul className="mt-2 space-y-1 text-sm text-warn" role="note">
      {warnings.map((w) => (
        <li key={w}>{w}</li>
      ))}
    </ul>
  );
}

/** Picture kinds whose information does not fit a short alt text (W3C "complex images"). */
const COMPLEX_KINDS = ["chart", "diagram", "map", "table_image", "text_image"];

function AiDraftNote(props: { kind?: string; note?: string; decorative?: boolean }) {
  return (
    <div className="mt-1 rounded-md border border-warn px-3 py-2 text-sm" role="note">
      <p className="font-semibold">
        {props.decorative
          ? "An AI draft marked this picture as decoration. Check that it adds no information."
          : "The text below is an AI draft. Check it against the picture before you save it."}
      </p>
      {props.kind && !props.decorative && (
        <p className="text-muted">Picture kind: {props.kind.replace("_", " ")}</p>
      )}
      {props.note && <p className="text-muted">To check: {props.note}</p>}
    </div>
  );
}

function FigureEditor(props: {
  block: Block;
  page: PagePlan;
  n: number;
  save: Save;
  pictures: PictureProps;
}) {
  const b = props.block;
  const decorative = b.flags.includes("decorative");
  const [alt, setAlt] = useState(b.alt_source === "placeholder" ? "" : b.alt);
  const [long, setLong] = useState(b.alt_long ?? "");
  const drawn = b.flags.includes("vector_figure");
  const aiDraft = b.alt_source === "claude" && !b.confirmed;
  const showLong = Boolean(b.alt_long) || COMPLEX_KINDS.includes(b.alt_kind ?? "");
  return (
    <li className="rounded-md border border-line p-3">
      <p className="text-sm font-semibold">Figure {props.n}</p>
      <FigureWarnings block={b} page={props.page} />
      {b.text && <p className="mt-1 text-sm text-muted">Text inside: {b.text}</p>}
      {b.caption && <p className="mt-1 text-sm text-muted">Caption: {b.caption}</p>}
      {aiDraft && <AiDraftNote kind={b.alt_kind} note={b.alt_note} decorative={decorative} />}
      <SamePictures {...props.pictures} picture={b.id} same={props.pictures.same.get(b.id)} />
      <form
        className="mt-2 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void props.save(
            { blocks: [{ id: b.id, alt, alt_long: long, decorative: false, confirmed: true }] },
            "Alt text saved.",
          );
        }}
      >
        <label className="flex flex-col gap-1 text-sm">
          Alt text (what the picture shows and why it is there)
          <textarea
            value={alt}
            onChange={(e) => setAlt(e.target.value)}
            rows={3}
            maxLength={1000}
            disabled={decorative}
            className="rounded-md border border-line bg-surface px-3 py-2"
          />
        </label>
        {showLong && !decorative && (
          <label className="flex flex-col gap-1 text-sm">
            Long description (values, steps or places a chart, diagram or map shows; read after the alt text)
            <textarea
              value={long}
              onChange={(e) => setLong(e.target.value)}
              rows={5}
              maxLength={2000}
              className="rounded-md border border-line bg-surface px-3 py-2"
            />
          </label>
        )}
        <div className="flex flex-wrap gap-2">
          <button
            type="submit"
            disabled={decorative || !alt.trim()}
            className="rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
          >
            Save alt text
          </button>
          {aiDraft && decorative && (
            <button
              type="button"
              onClick={() =>
                void props.save({ blocks: [{ id: b.id, confirmed: true }] }, "Kept as decoration.")
              }
              className="rounded-md bg-button px-3 py-1.5 font-semibold text-white"
            >
              Yes, it is decoration
            </button>
          )}
          <button
            type="button"
            onClick={() =>
              void props.save(
                { blocks: [{ id: b.id, decorative: !decorative, confirmed: true }] },
                decorative ? "Figure will be read again." : "Marked as decoration.",
              )
            }
            className="rounded-md border border-line px-3 py-1.5"
          >
            {decorative ? "It carries information" : "It is decoration only"}
          </button>
          {drawn && (
            <button
              type="button"
              onClick={() =>
                void props.save(
                  { blocks: [{ id: b.id, role: "paragraph", confirmed: true }] },
                  "Now read as text.",
                )
              }
              className="rounded-md border border-line px-3 py-1.5"
            >
              It is text, read it
            </button>
          )}
        </div>
      </form>
    </li>
  );
}

const ITEM_LABEL: Record<RepairItem["kind"], string> = {
  figure_alt: "Picture without a description",
  new_figure: "Picture that had no tag",
  new_paragraph: "Text that had no tag, now a paragraph",
  role_guess: "Custom tag type given a meaning",
  heading_level: "Heading level changed",
  drawing: "Large drawing marked as decoration",
  unreadable_page: "Page read only in part",
  structure_fix: "Author's table or list completed",
  new_heading: "Paragraph that looks like a heading, now one",
};

function RepairSummary(props: {
  repair: Repair;
  busy: boolean;
  save: (edits: RepairEdits, message: string) => Promise<void>;
  pictures: PictureProps;
}) {
  const r = props.repair;
  const figures = r.items.filter((i) => i.kind === "figure_alt" || i.kind === "new_figure");
  const headings = r.items.filter((i) => i.kind === "new_heading");
  const others = r.items.filter((i) => !figures.includes(i) && !headings.includes(i));
  const kept = Object.entries(r.kept).filter(([, n]) => n > 0);
  return (
    <div className="max-w-2xl space-y-5">
      <p>
        The author&apos;s tags were kept and repaired: {r.reason}.
        {kept.length > 0 && ` Kept: ${kept.map(([k, n]) => `${n} ${k}`).join(", ")}.`}
      </p>
      {Object.keys(r.changes).length > 0 && (
        <div>
          <p className="font-semibold">What changed</p>
          <ul className="mt-1 list-disc pl-5 text-sm">
            {Object.entries(r.changes).map(([k, n]) => (
              <li key={k}>
                {n} {k}
              </li>
            ))}
          </ul>
        </div>
      )}
      {figures.length > 0 && (
        <div>
          <p className="font-semibold">Pictures</p>
          <ul className="mt-2 space-y-3">
            {figures.map((i) => (
              <RepairFigure
                key={i.id + (r.reviewed_alts[i.id] ?? "")}
                item={i}
                saved={r.reviewed_alts[i.id] ?? ""}
                {...props}
              />
            ))}
          </ul>
        </div>
      )}
      {headings.length > 0 && <RepairHeadings items={headings} {...props} />}
      {others.length > 0 && (
        <div>
          <p className="font-semibold">Changes to look at in the file</p>
          <ul className="mt-1 list-disc pl-5 text-sm">
            {others.map((i) => (
              <li key={i.id}>
                {ITEM_LABEL[i.kind]}
                {i.page !== null && `, page ${i.page + 1}`}: {i.text}
                {i.confirmed && " (checked)"}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function RepairHeadings(props: {
  items: RepairItem[];
  busy: boolean;
  save: (edits: RepairEdits, message: string) => Promise<void>;
}) {
  const open = props.items.filter((i) => !i.confirmed).length;
  return (
    <div>
      <p className="font-semibold">Headings added from the author&apos;s paragraphs</p>
      <p className="mt-1 text-sm text-muted">
        These lines look like headings on the page but were tagged as plain text, so a screen reader user
        couldn&apos;t jump to them.
        {open > 0 && ` ${open} to check: keep each one that is a heading.`}
      </p>
      <ul className="mt-2 space-y-1 text-sm">
        {props.items.map((i) => {
          const [level, ...rest] = i.text.split(": ");
          const text = rest.join(": ");
          return (
            <li key={i.id} className="flex flex-wrap items-center gap-2">
              <span className={i.undone ? "text-muted line-through" : ""}>
                {i.page !== null && `Page ${i.page + 1}, `}
                {i.undone ? "kept as text" : level}: {text}
                {!i.confirmed && " (check)"}
              </span>
              {!i.undone && !i.confirmed && (
                <button
                  type="button"
                  aria-label={`Keep heading: “${text}”`}
                  disabled={props.busy}
                  onClick={() => void props.save({ headings: { [i.id]: true } }, "Heading kept.")}
                  className="rounded-md border border-line px-2 py-0.5 disabled:opacity-40"
                >
                  Keep heading
                </button>
              )}
              <button
                type="button"
                aria-label={`${i.undone ? "Make it a heading" : "Not a heading"}: “${text}”`}
                disabled={props.busy}
                onClick={() =>
                  void props.save(
                    { headings: { [i.id]: Boolean(i.undone) } },
                    i.undone ? "Heading restored." : "Kept as the author's paragraph.",
                  )
                }
                className="rounded-md border border-line px-2 py-0.5 disabled:opacity-40"
              >
                {i.undone ? "Make it a heading" : "Not a heading"}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function RepairFigure(props: {
  item: RepairItem;
  saved: string;
  busy: boolean;
  save: (edits: RepairEdits, message: string) => Promise<void>;
  pictures: PictureProps;
}) {
  const i = props.item;
  const [alt, setAlt] = useState(props.saved || (i.alt_source === "placeholder" ? "" : i.alt));
  return (
    <li className="rounded-md border border-line p-3">
      <p className="text-sm font-semibold">
        {ITEM_LABEL[i.kind]}
        {i.page !== null && `, page ${i.page + 1}`}
      </p>
      {i.alt_source === "claude" && !i.confirmed && !props.saved && <AiDraftNote note={i.alt_note} />}
      {i.alt_source === "placeholder" && i.alt_note && (
        <p className="mt-1 text-sm text-muted" role="note">
          AI draft note: {i.alt_note}
        </p>
      )}
      <SamePictures {...props.pictures} picture={i.id} same={props.pictures.same.get(i.id)} />
      <form
        className="mt-2 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void props.save({ alts: { [i.id]: alt } }, "Alt text saved.");
        }}
      >
        <label className="flex flex-col gap-1 text-sm">
          Alt text (what the picture shows and why it is there)
          <textarea
            value={alt}
            onChange={(e) => setAlt(e.target.value)}
            rows={3}
            maxLength={1000}
            className="rounded-md border border-line bg-surface px-3 py-2"
          />
        </label>
        <button
          type="submit"
          disabled={props.busy || !alt.trim()}
          className="self-start rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
        >
          Save alt text
        </button>
      </form>
    </li>
  );
}

const FORM_KIND: Record<FormField["kind"], string> = {
  text: "Text box",
  check: "Check box",
  radio: "Choice group",
  choice: "Drop-down list",
  list: "List box",
  push: "Button",
  signature: "Signature box",
};

const FORM_SOURCE: Record<FormField["source"], string> = {
  author: "the file's own name",
  left: "the label to its left",
  above: "the label above it",
  inside: "the text inside the box",
  right: "the label to its right",
  below: "the text below it",
  name: "the field's internal name (a guess)",
  reviewer: "a reviewer",
  none: "nothing found",
};

// why a name was sent to a person, in the words of FLAG_TEXT in engine/src/a11y_engine/forms/plan.py
const FORM_FLAG: Record<string, string> = {
  ambiguous: "two labels are about as close",
  far: "the nearest label is far away",
  shared: "other fields have the same label",
  long: "the label is long; check it is the field's name and not an instruction",
  from_name: "no visible label; the name comes from the field's internal name",
  no_label: "no label found",
  no_question: "the question for this group was not found",
  no_options: "the choices of this group have no visible labels",
  push_button: "a button: check its name says what it does",
  partial: "the label may be cut from a longer line; check it reads as a whole name",
  several: "several numbered labels or a list of codes were read together; check which is this field's",
  heading: "the label looks like a section heading, not this field's name",
  between: "the label is under this field and may belong to the field below it",
  under: "the label is under this field while this page puts labels above; check it",
  prefix: "a short code beside the box was joined to the question above it; check the name",
  unreadable: "the page's text does not read as words (a font without a text map); type the name you see",
};

function formFlags(flags: string[]): string {
  return flags.map((x) => FORM_FLAG[x] ?? x).join("; ");
}

function FormFields(props: {
  forms: FormPlan;
  busy: boolean;
  save: (edits: FormEdits, message: string) => Promise<void>;
}) {
  const fields = props.forms.fields;
  const toCheck = fields.filter((f) => f.needs_review && !f.confirmed);
  const [showAll, setShowAll] = useState(toCheck.length === 0);
  const shown = showAll ? fields : toCheck;
  return (
    <div className="max-w-2xl space-y-4">
      <p className="font-semibold">Form fields</p>
      <p className="text-sm">
        {fields.length} fillable field(s). A screen reader says each name below when the field is reached.
        {toCheck.length > 0
          ? ` ${toCheck.length} name(s) need a person to check them.`
          : " Every name came from a clear label."}
        {props.forms.xfa &&
          " This file also carries an older XFA form that some readers show instead, so check every name before approving."}
      </p>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
        Show every field, not only the ones to check
      </label>
      <ul className="space-y-3">
        {shown.map((f) => (
          <FormFieldEditor key={`${f.id}-${f.label}-${f.required}`} field={f} {...props} />
        ))}
      </ul>
      {toCheck.length > 0 && (
        <button
          type="button"
          disabled={props.busy}
          onClick={() => void props.save({ confirm_all: true }, "Every form field name marked as checked.")}
          className="rounded-md border border-line px-3 py-1.5 text-sm disabled:opacity-40"
        >
          I checked every name; mark them all as right
        </button>
      )}
    </div>
  );
}

function FormFieldEditor(props: {
  field: FormField;
  busy: boolean;
  save: (edits: FormEdits, message: string) => Promise<void>;
}) {
  const f = props.field;
  const [name, setName] = useState(f.label);
  const [required, setRequired] = useState(f.required);
  const page = f.widgets[0] ? `, page ${f.widgets[0].page + 1}` : "";
  const options = f.widgets.map((w) => w.option).filter(Boolean);
  const inputId = `form-name-${f.id}`;
  return (
    <li className="rounded-md border border-line p-3">
      <p className="text-sm font-semibold">
        {FORM_KIND[f.kind]}
        {page}
        {f.needs_review && !f.confirmed && " (check)"}
      </p>
      <p className="mt-1 text-xs text-muted">
        Name from {FORM_SOURCE[f.source]}. Internal name: {f.name}
        {options.length > 1 && `. Choices: ${options.join(", ")}`}
      </p>
      {f.flags.length > 0 && !f.confirmed && <p className="mt-1 text-xs text-warn">{formFlags(f.flags)}</p>}
      <form
        className="mt-2 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void props.save({ names: { [f.id]: name }, required: { [f.id]: required } }, "Field name saved.");
        }}
      >
        <label htmlFor={inputId} className="text-sm">
          Name a screen reader says
        </label>
        <input
          id={inputId}
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={300}
          className="rounded-md border border-line bg-surface px-3 py-2"
        />
        {!f.required_flag && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={required} onChange={(e) => setRequired(e.target.checked)} />
            The form shows this field is required
          </label>
        )}
        <div className="flex flex-wrap gap-2">
          <button
            type="submit"
            disabled={props.busy || !name.trim()}
            className="rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
          >
            Save name
          </button>
          {f.needs_review && !f.confirmed && name === f.label && required === f.required && (
            <button
              type="button"
              disabled={props.busy || !f.label}
              onClick={() => void props.save({ confirmed: { [f.id]: true } }, "Field name marked as right.")}
              className="rounded-md border border-line px-3 py-1.5 text-sm disabled:opacity-40"
            >
              The name is right
            </button>
          )}
        </div>
      </form>
    </li>
  );
}

function Decision(props: {
  token: string;
  data: ReviewPayload;
  openItems: string[];
  save?: Save;
  onClose: () => void;
  onError: (e: unknown) => void;
}) {
  const { data } = props;
  const [reviewer, setReviewer] = useState("");
  const [note, setNote] = useState("");
  const [checked, setChecked] = useState(false);
  const [items, setItems] = useState<string[]>([]);
  const before = data.verapdf_before;
  const after = data.verapdf_after;
  const integ = data.integrity;

  const decide = async (approved: boolean) => {
    try {
      await reviewApi.decide(props.token, data.job.id, approved, reviewer || "reviewer", note);
      props.onClose();
    } catch (e) {
      if (e instanceof ReviewError && e.items.length) setItems(e.items);
      props.onError(e);
    }
  };

  return (
    <div className="max-w-2xl space-y-5">
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
        <div className="rounded-md border border-line p-3">
          <dt className="text-muted">veraPDF rules failing</dt>
          <dd className="text-lg font-semibold">
            {before?.failed_rules ?? "?"} → {after?.failed_rules ?? "?"}
          </dd>
        </div>
        <div className="rounded-md border border-line p-3">
          <dt className="text-muted">Pages that look different</dt>
          <dd className="text-lg font-semibold">{integ ? integ.pages_rendering_differently.length : "?"}</dd>
        </div>
        <div className="rounded-md border border-line p-3">
          <dt className="text-muted">Text unchanged</dt>
          <dd className="text-lg font-semibold">
            {integ ? (integ.text_identical ? "Yes" : "Improved") : "?"}
          </dd>
        </div>
      </dl>
      {integ?.pages_with_new_letter_outlines && integ.pages_with_new_letter_outlines.length > 0 && (
        <p className="text-sm">
          Fonts the file did not carry were embedded with free fonts of the same letter widths. No text moved;
          letter outlines may differ slightly on page {integ.pages_with_new_letter_outlines.join(", ")}.
        </p>
      )}
      {data.notes && data.notes.length > 0 && (
        <div>
          <p className="font-semibold">Good to know</p>
          <ul className="mt-1 list-disc pl-5 text-sm">
            {data.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
      )}
      <ReadAloud
        key={JSON.stringify(data.verapdf_after) + data.open_items.join()}
        token={props.token}
        jobId={data.job.id}
      />
      <p className="text-sm text-muted">
        These are machine checks only. Whether alt text is meaningful and the reading order makes sense is
        your call; the file is not certified as compliant.
      </p>
      {[...props.openItems, ...items].length > 0 && (
        <div>
          <p className="font-semibold">Still to check</p>
          <ul className="mt-1 list-disc pl-5 text-sm">
            {[...new Set([...props.openItems, ...items])].map((i) => (
              <li key={i}>{i}</li>
            ))}
          </ul>
          {props.save && (
            <label className="mt-3 flex items-center gap-2 text-sm">
              <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />I
              looked at every flagged item on screen
            </label>
          )}
          {props.save && (
            <button
              type="button"
              disabled={!checked}
              onClick={() => void props.save?.({ confirm_all: true }, "All items marked as checked.")}
              className="mt-2 rounded-md border border-line px-3 py-1.5 disabled:opacity-40"
            >
              Mark flagged items as checked
            </button>
          )}
        </div>
      )}
      <label className="flex flex-col gap-1 text-sm">
        Your name
        <input
          value={reviewer}
          onChange={(e) => setReviewer(e.target.value)}
          className="w-60 rounded-md border border-line bg-surface px-3 py-2"
        />
      </label>
      <label className="flex flex-col gap-1 text-sm">
        Note (sent back with a rejection)
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          rows={2}
          className="rounded-md border border-line bg-surface px-3 py-2"
        />
      </label>
      <div className="flex gap-3">
        <button
          type="button"
          onClick={() => void decide(true)}
          className="rounded-md bg-button px-4 py-2 font-semibold text-white"
        >
          Approve and release
        </button>
        <button
          type="button"
          onClick={() => void decide(false)}
          className="rounded-md border border-line px-4 py-2"
        >
          Send back
        </button>
      </div>
    </div>
  );
}
