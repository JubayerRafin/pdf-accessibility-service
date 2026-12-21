"use client";

import { useEffect, useState } from "react";

import { reviewApi } from "@/lib/review/api";
import type { SamePicture, SamePictureMatch, SamePictureTarget } from "@/lib/review/types";

/** Copy a description between copies of one picture (ADR 18): the reviewer picks the copies. */
export type CopyDescription = (
  sourceJob: string,
  picture: string,
  targets: SamePictureTarget[],
) => Promise<void>;

function where(m: SamePictureMatch, jobId: string) {
  const file = m.job_id === jobId ? "this file" : m.file_name || "another file";
  return `${file}, page ${m.page + 1}`;
}

function described(m: SamePictureMatch) {
  if (m.decorative) return "decoration, not read aloud";
  return [m.alt, m.alt_long].filter((t) => t.trim()).join(" ");
}

function Thumb(props: { token: string; jobId: string; picture: string; label: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let url: string | null = null;
    let live = true;
    reviewApi
      .pictureImage(props.token, props.jobId, props.picture)
      .then((u) => {
        url = u;
        if (live) setSrc(u);
      })
      .catch(() => undefined);
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [props.token, props.jobId, props.picture]);
  if (!src) return <span className="inline-block h-12 w-12 rounded bg-surface" aria-hidden="true" />;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- a blob URL from the engine
    <img
      src={src}
      alt={props.label}
      className="h-12 w-auto max-w-24 rounded border border-line object-contain"
    />
  );
}

export function SamePictures(props: {
  token: string;
  jobId: string;
  picture: string;
  same?: SamePicture;
  busy: boolean;
  copy: CopyDescription;
}) {
  const s = props.same;
  const open = (s?.matches ?? []).filter((m) => m.editable && !m.described);
  const [picked, setPicked] = useState<Set<string>>(() => new Set(open.map((m) => `${m.job_id}/${m.id}`)));
  if (!s || !s.matches.length) return null;
  const sources = s.matches.filter((m) => m.described);
  const others = new Set(s.matches.map((m) => m.job_id)).size;
  const heading = `Same picture ${s.matches.length} more ${s.matches.length === 1 ? "time" : "times"}${
    others > 1 || s.matches.some((m) => m.job_id !== props.jobId) ? ", also in other files" : ""
  }`;

  if (s.described) {
    if (!open.length)
      return <p className="mt-2 text-sm text-muted">{heading}. Every copy already has a description.</p>;
    const targets = open.filter((m) => picked.has(`${m.job_id}/${m.id}`));
    return (
      <fieldset className="mt-3 rounded-md border border-line p-3 text-sm">
        <legend className="px-1 font-semibold">{heading}</legend>
        <p className="text-muted">
          Untick a copy that is a different picture, or that needs other words where it stands.
        </p>
        <ul className="mt-2 space-y-2">
          {open.map((m) => {
            const key = `${m.job_id}/${m.id}`;
            return (
              <li key={key}>
                <label className="flex items-center gap-3">
                  <input
                    type="checkbox"
                    checked={picked.has(key)}
                    onChange={(e) => {
                      const next = new Set(picked);
                      if (e.target.checked) next.add(key);
                      else next.delete(key);
                      setPicked(next);
                    }}
                  />
                  <Thumb
                    token={props.token}
                    jobId={m.job_id}
                    picture={m.id}
                    label={`Copy in ${where(m, props.jobId)}`}
                  />
                  <span>{where(m, props.jobId)}</span>
                </label>
              </li>
            );
          })}
        </ul>
        <button
          type="button"
          disabled={props.busy || !targets.length}
          onClick={() =>
            void props.copy(
              props.jobId,
              props.picture,
              targets.map((m) => ({ job_id: m.job_id, id: m.id })),
            )
          }
          className="mt-3 rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
        >
          Use this description for {targets.length} {targets.length === 1 ? "copy" : "copies"}
        </button>
      </fieldset>
    );
  }

  if (!sources.length)
    return (
      <p className="mt-2 text-sm text-muted">
        {heading}. Once you describe it, you can use the same words for the copies.
      </p>
    );
  return (
    <div className="mt-3 rounded-md border border-line p-3 text-sm">
      <p className="font-semibold">{heading}</p>
      <ul className="mt-2 space-y-2">
        {sources.slice(0, 3).map((m) => (
          <li key={`${m.job_id}/${m.id}`} className="flex flex-wrap items-center gap-3">
            <Thumb
              token={props.token}
              jobId={m.job_id}
              picture={m.id}
              label={`Described copy in ${where(m, props.jobId)}`}
            />
            <span className="min-w-0 flex-1">
              Described in {where(m, props.jobId)}: <q>{described(m)}</q>
            </span>
            <button
              type="button"
              disabled={props.busy}
              onClick={() => void props.copy(m.job_id, m.id, [{ job_id: props.jobId, id: props.picture }])}
              className="rounded-md border border-line px-3 py-1.5"
            >
              Use this description
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
