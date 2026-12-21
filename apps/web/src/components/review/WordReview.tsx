"use client";

import { useEffect, useState } from "react";

import { reviewApi } from "@/lib/review/api";
import type { WordEdits, WordFinding, WordPicture, WordReport, WordTable } from "@/lib/review/types";

type SaveWord = (edits: WordEdits, message: string) => Promise<void>;

const SEVERITY: Record<WordFinding["severity"], string> = {
  error: "Error",
  warning: "Warning",
  tip: "Tip",
};

/** Is a finding still waiting for the reviewer? Same rule as Finding.open() in the engine. */
export function wordOpen(f: WordFinding): boolean {
  return !f.confirmed && (!f.fixed || f.needs_review);
}

/**
 * The Word step (ADR 22). Edits go into the fixed Word file and the PDF is made again from it,
 * so the Word file and the PDF always say the same. Confirming says "I checked this": the
 * finding stays in the client's report as something for the author to change in Word.
 */
export function WordReview(props: {
  token: string;
  jobId: string;
  word: WordReport;
  busy: boolean;
  save: SaveWord;
}) {
  const { word } = props;
  const open = word.before.filter(wordOpen);
  const b = word.counts_before;
  const a = word.counts_after;
  return (
    <section aria-labelledby="word-h" className="space-y-5 rounded-[10px] border border-line p-4">
      <h3 id="word-h" className="text-lg font-semibold">
        Word file
      </h3>
      <p className="text-sm">
        The client sent a Word file. Word checks: {b.error} error(s), {b.warning} warning(s), {b.tip} tip(s)
        before; {a.error} error(s), {a.warning} warning(s), {a.tip} tip(s) now. Changes here go into the Word
        file, and the PDF is made again from it (this takes a little while).
      </p>
      <WordSettings title={word.title} language={word.language} busy={props.busy} save={props.save} />
      <WordPictures {...props} pictures={word.pictures.filter((p) => p.needs_alt)} />
      <WordTables
        tables={word.tables.filter((t) => t.rows > 1 && t.cols > 1)}
        busy={props.busy}
        save={props.save}
      />
      <div>
        <h4 className="font-semibold">Findings ({open.length} to check)</h4>
        <ul className="mt-2 space-y-2 text-sm">
          {word.before.map((f) => (
            <li key={f.id} className="rounded-md border border-line p-2">
              <span className="font-semibold">{SEVERITY[f.severity]}:</span> {f.words} ({f.where}).{" "}
              {f.fixed ? f.fix : f.detail}
              {f.confirmed ? " Checked by a reviewer." : wordOpen(f) ? " To check." : ""}
            </li>
          ))}
        </ul>
        {open.length > 0 && (
          <button
            type="button"
            disabled={props.busy}
            onClick={() =>
              void props.save(
                { confirm: open.map((f) => f.id) },
                "Word findings checked. Those not fixed stay in the client's report for the author.",
              )
            }
            className="mt-3 rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
          >
            I checked the {open.length} Word finding{open.length === 1 ? "" : "s"} above
          </button>
        )}
      </div>
    </section>
  );
}

function WordSettings(props: { title: string; language: string; busy: boolean; save: SaveWord }) {
  const [title, setTitle] = useState(props.title);
  const [language, setLanguage] = useState(props.language);
  return (
    <form
      className="flex max-w-xl flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        const edits: WordEdits = {};
        if (title.trim() && title !== props.title) edits.title = title;
        if (language.trim() && language !== props.language) edits.language = language;
        if (Object.keys(edits).length) void props.save(edits, "Title and language saved in the Word file.");
      }}
    >
      <label className="flex flex-col gap-1 text-sm">
        Document title
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          maxLength={300}
          className="rounded-md border border-line bg-surface px-3 py-2"
        />
      </label>
      <label className="flex flex-col gap-1 text-sm">
        Language (for example en or en-US)
        <input
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          maxLength={35}
          className="w-40 rounded-md border border-line bg-surface px-3 py-2"
        />
      </label>
      <button
        type="submit"
        disabled={props.busy}
        className="self-start rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
      >
        Save title and language
      </button>
    </form>
  );
}

function WordPictures(props: {
  token: string;
  jobId: string;
  pictures: WordPicture[];
  busy: boolean;
  save: SaveWord;
}) {
  if (!props.pictures.length) return null;
  return (
    <div>
      <h4 className="font-semibold">Pictures and objects</h4>
      <ul className="mt-2 space-y-3">
        {props.pictures.map((p) => (
          <WordPictureEditor key={`${p.index}:${p.alt}:${p.decorative}`} {...props} picture={p} />
        ))}
      </ul>
    </div>
  );
}

function WordPictureEditor(props: {
  token: string;
  jobId: string;
  picture: WordPicture;
  busy: boolean;
  save: SaveWord;
}) {
  const p = props.picture;
  const [alt, setAlt] = useState(p.alt);
  const [decorative, setDecorative] = useState(p.decorative);
  const [src, setSrc] = useState<string | null>(null);
  const { token, jobId } = props;
  useEffect(() => {
    if (!p.image_part) return;
    let url: string | null = null;
    let live = true;
    reviewApi
      .wordPicture(token, jobId, p.index)
      .then((u) => {
        url = u;
        if (live) setSrc(u);
      })
      .catch(() => undefined);
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [token, jobId, p.index, p.image_part]);
  const label =
    p.kind === "picture" || p.kind === "vml-picture" ? "Picture" : p.kind === "chart" ? "Chart" : "Object";
  return (
    <li className="rounded-md border border-line p-3">
      <p className="text-sm font-semibold">
        {label} {p.index}
        {p.decorative ? " (decorative)" : p.alt ? "" : " (no description)"}
      </p>
      {src ? (
        // a picture from the client's file, shown to the reviewer only
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt={`${label} ${p.index} of the Word file`} className="mt-2 max-h-48 max-w-full" />
      ) : (
        <p className="mt-1 text-sm text-muted">See it on the page of the fixed PDF.</p>
      )}
      {p.near_text && <p className="mt-1 text-sm whitespace-pre-line text-muted">{p.near_text}</p>}
      <form
        className="mt-2 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void props.save(
            {
              pictures: [
                decorative
                  ? { index: p.index, decorative: true }
                  : { index: p.index, alt, decorative: false },
              ],
            },
            decorative
              ? `${label} ${p.index} marked as decorative.`
              : `Description of ${label.toLowerCase()} ${p.index} saved.`,
          );
        }}
      >
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={decorative} onChange={(e) => setDecorative(e.target.checked)} />
          Decorative (a screen reader skips it)
        </label>
        {!decorative && (
          <label className="flex flex-col gap-1 text-sm">
            Alt text (what it shows and why it is there)
            <textarea
              value={alt}
              onChange={(e) => setAlt(e.target.value)}
              rows={3}
              maxLength={1000}
              className="rounded-md border border-line bg-surface px-3 py-2"
            />
          </label>
        )}
        <button
          type="submit"
          disabled={props.busy || (!decorative && !alt.trim())}
          className="self-start rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
        >
          Save
        </button>
      </form>
    </li>
  );
}

function WordTables(props: { tables: WordTable[]; busy: boolean; save: SaveWord }) {
  if (!props.tables.length) return null;
  return (
    <div>
      <h4 className="font-semibold">Tables</h4>
      <ul className="mt-2 space-y-2 text-sm">
        {props.tables.map((t) => (
          <li key={t.index} className="flex flex-wrap items-center gap-3 rounded-md border border-line p-2">
            <span>
              Table {t.index} ({t.rows} rows, {t.cols} columns), first row:{" "}
              {t.first_row.join(" | ") || "(empty)"}
            </span>
            <button
              type="button"
              disabled={props.busy}
              aria-pressed={t.header}
              onClick={() =>
                void props.save(
                  { tables: [{ index: t.index, header: !t.header }] },
                  t.header
                    ? `Table ${t.index}: first row is no longer a header row.`
                    : `Table ${t.index}: first row marked as the header row.`,
                )
              }
              className="rounded-md border border-line px-2 py-1 disabled:opacity-40"
            >
              {t.header
                ? "First row is the header row (click to undo)"
                : "Mark the first row as the header row"}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
