"use client";

import { useState } from "react";

import { reviewApi } from "@/lib/review/api";
import type { Block, BlockLine, ReviewPayload, SplitRequest } from "@/lib/review/types";

export interface SplitActions {
  token: string;
  jobId: string;
  busy: boolean;
  split: (request: SplitRequest) => Promise<ReviewPayload | null>;
  join: (block: string) => Promise<boolean>;
  onError: (e: unknown) => void;
}

/** The role menu of a part stays on screen after a split or a join, so focus goes back to it. */
export const roleMenuId = (block: string) => `role-${block}`;
const focusRole = (block: string) =>
  requestAnimationFrame(() => document.getElementById(roleMenuId(block))?.focus());

const BUTTON = "rounded-md border border-line px-3 py-1.5 hover:border-primary disabled:opacity-40";

/** Split a part the engine joined, most often a heading and the paragraph below it. */
export function SplitBlock(props: { block: Block; actions: SplitActions }) {
  const { block, actions } = props;
  const [lines, setLines] = useState<BlockLine[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [after, setAfter] = useState(0);
  const [role, setRole] = useState<SplitRequest["role"]>("heading");
  const name = `“${block.text.slice(0, 40)}”`;

  const open = async () => {
    setLoading(true);
    try {
      const found = (await reviewApi.blockLines(actions.token, actions.jobId, block.id)).lines;
      setLines(found);
      setAfter(found.findIndex((l) => l.can_split_after) + 1);
    } catch (e) {
      actions.onError(e);
    } finally {
      setLoading(false);
    }
  };

  const close = () => {
    setLines(null);
    focusRole(block.id);
  };

  if (!lines)
    return (
      <button
        type="button"
        className={`mt-2 text-sm ${BUTTON}`}
        disabled={loading || actions.busy}
        aria-label={`Split ${name}`}
        onClick={() => void open()}
      >
        {loading ? "Reading the lines…" : "Split"}
      </button>
    );

  if (after === 0)
    return (
      <div className="mt-2 text-sm">
        <p role="status">
          {lines.length < 2
            ? "This part has only one line, so there is nothing to split."
            : "The PDF draws these lines as one piece, so they can’t be split here."}
        </p>
        <button type="button" className={`mt-2 ${BUTTON}`} onClick={close}>
          Close
        </button>
      </div>
    );

  return (
    <form
      className="mt-2 space-y-3 border-t border-line pt-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        void actions.split({ block: block.id, after, role }).then((done) => {
          if (done) close();
        });
      }}
    >
      <fieldset>
        <legend className="font-semibold">Which line does the first part end with?</legend>
        <div className="mt-2 max-h-64 space-y-1 overflow-y-auto">
          {lines.slice(0, -1).map((line, i) => (
            <label key={i} className="flex items-start gap-2 py-0.5">
              <input
                type="radio"
                name={`split-${block.id}`}
                className="mt-1"
                checked={after === i + 1}
                disabled={!line.can_split_after}
                onChange={() => setAfter(i + 1)}
                autoFocus={after === i + 1 && i === lines.findIndex((l) => l.can_split_after)}
              />
              <span>
                {line.text}
                {!line.can_split_after && " (joined to the next line in the PDF)"}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <label className="flex flex-wrap items-center gap-2">
        The first part is a
        <select
          value={role}
          onChange={(e) => setRole(e.target.value as SplitRequest["role"])}
          className="rounded-md border border-line bg-surface px-2 py-1"
        >
          <option value="heading">Heading</option>
          <option value="paragraph">Paragraph</option>
        </select>
      </label>
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          disabled={actions.busy}
          className="rounded-md bg-button px-3 py-1.5 font-semibold text-white disabled:opacity-40"
        >
          {actions.busy ? "Splitting…" : "Split here"}
        </button>
        <button type="button" className={BUTTON} disabled={actions.busy} onClick={close}>
          Cancel
        </button>
      </div>
    </form>
  );
}

/** Undo a split. */
export function JoinBlock(props: { block: Block; actions: SplitActions }) {
  const { block, actions } = props;
  const from = block.split_from;
  if (!from) return null;
  return (
    <button
      type="button"
      className={`mt-2 mr-2 text-sm ${BUTTON}`}
      disabled={actions.busy}
      aria-label={`Undo the split of “${block.text.slice(0, 40)}”`}
      onClick={() => void actions.join(block.id).then((done) => done && focusRole(from))}
    >
      Undo split
    </button>
  );
}
