"use client";

import { useEffect, useId, useRef, useState } from "react";

import { clock, type DemoFile, lineAt, results, type SpokenLine } from "@/lib/see-it-work";

import styles from "./demo.module.css";
import { useReading } from "./useReading";

type Side = "before" | "after";

const SIDES: { side: Side; label: string }[] = [
  { side: "before", label: "Before the fix" },
  { side: "after", label: "After the fix" },
];

/**
 * Plays the saved reading of one file at a time. The sound is a saved file, not the browser's own
 * voice, so it is the same everywhere. Nothing starts by itself, and the words are in the page.
 */
export function Player({ files }: { files: DemoFile[] }) {
  const id = useId();
  const transcript = useRef<HTMLDivElement>(null);
  const [slug, setSlug] = useState(files[0].slug);
  const [side, setSide] = useState<Side>("before");

  const file = files.find((f) => f.slug === slug) ?? files[0];
  const version = file[side];
  const { state, time, failed, play, pause, stop } = useReading(version.audio.src);
  const running = state === "playing" || state === "loading";
  const current = state === "playing" || state === "paused" ? lineAt(version.lines, time) : -1;

  const choose = (next: { slug?: string; side?: Side }) => {
    stop();
    if (next.slug) setSlug(next.slug);
    if (next.side) setSide(next.side);
    transcript.current?.scrollTo({ top: 0 });
  };

  // Keep the line being read in view inside the transcript, without moving the page itself.
  useEffect(() => {
    const box = transcript.current;
    const line = box?.querySelector<HTMLElement>('[data-current="true"]');
    if (!box || !line) return;
    const above = line.offsetTop < box.scrollTop + 24;
    const below = line.offsetTop + line.offsetHeight > box.scrollTop + box.clientHeight - 24;
    if (above || below) box.scrollTo({ top: Math.max(0, line.offsetTop - box.clientHeight / 3) });
  }, [current]);

  const box = current >= 0 ? version.lines[current].box : [];
  const name = side === "before" ? "the original" : "the fixed file";

  return (
    <div>
      <fieldset className={styles.files}>
        <legend>Pick a real US government file</legend>
        <div className={styles.fileGrid}>
          {files.map((f) => (
            <label key={f.slug} className={styles.file}>
              <input
                type="radio"
                name={`${id}-file`}
                checked={f.slug === slug}
                onChange={() => choose({ slug: f.slug })}
              />
              <span>
                <strong>{f.title}</strong>
                <span>{f.note}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <section aria-labelledby={`${id}-title`} className={styles.player}>
        <div className={styles.reading}>
          <h2 id={`${id}-title`}>{file.title}</h2>
          <fieldset className={styles.sides}>
            <legend className={styles.hidden}>Version to listen to</legend>
            {SIDES.map((s) => (
              <label key={s.side}>
                <input
                  type="radio"
                  name={`${id}-side`}
                  checked={s.side === side}
                  onChange={() => choose({ side: s.side })}
                />
                <span>{s.label}</span>
              </label>
            ))}
          </fieldset>

          <p className={styles.listen}>
            <strong>Listen for:</strong> {side === "before" ? file.listenBefore : file.listenAfter}
          </p>

          <div className={styles.controls}>
            <button type="button" className={styles.play} onClick={running ? pause : play}>
              <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
                {running ? <path d="M3 2h4v12H3zM9 2h4v12H9z" /> : <path d="M3 1.5v13l11-6.5z" />}
              </svg>
              {running ? "Pause" : `Play ${name}`}
            </button>
            <button type="button" className={styles.stop} onClick={stop} aria-disabled={state === "stopped"}>
              Stop
            </button>
            <span className={styles.time}>
              <span className={styles.hidden}>Time: </span>
              {state === "loading"
                ? "Loading the sound…"
                : `${clock(time)} of ${clock(version.audio.seconds)}`}
            </span>
          </div>
          {failed && (
            <p role="alert" className={styles.failed}>
              This browser couldn&apos;t play the sound. Every word is in the transcript below.
            </p>
          )}
          <div className={styles.transcript} data-side={side}>
            <h3 id={`${id}-words`}>What a screen reader gets: {side}</h3>
            <div
              ref={transcript}
              className={styles.lines}
              role="region"
              aria-labelledby={`${id}-words`}
              tabIndex={0}
            >
              <ol>
                {version.lines.map((line, i) => (
                  <li key={i} data-current={i === current || undefined}>
                    <Words line={line} />
                  </li>
                ))}
              </ol>
            </div>
          </div>
          <p className={styles.key}>
            <span className={styles.say}>Labels like this</span> are announced from the file&apos;s tags. The
            rest is the file&apos;s own text.
          </p>
        </div>

        <figure className={styles.page}>
          <div className={styles.sheet}>
            {/* eslint-disable-next-line @next/next/no-img-element -- a saved picture, already the right size */}
            <img
              src={file.picture.src}
              width={file.picture.width}
              height={file.picture.height}
              alt={`Page 1 of the ${file.title.toLowerCase()}. Its words are in the transcript.`}
            />
            {box.length === 4 && (
              <span
                aria-hidden="true"
                data-testid="marker"
                className={styles.marker}
                style={{ left: `${box[0]}%`, top: `${box[1]}%`, width: `${box[2]}%`, height: `${box[3]}%` }}
              />
            )}
          </div>
          <figcaption>
            {file.pixelsChanged === 0
              ? "The page looks the same before and after: no pixel changed."
              : "The page before the fix."}
          </figcaption>
        </figure>
      </section>

      <Details file={file} id={id} />
    </div>
  );
}

function Words({ line }: { line: SpokenLine }) {
  return line.parts.map((p, i) =>
    "say" in p ? (
      <span key={i}>
        <span className={styles.say}>{p.say}</span>{" "}
      </span>
    ) : (
      <span key={i}>{p.text} </span>
    ),
  );
}

function Details({ file, id }: { file: DemoFile; id: string }) {
  return (
    <section aria-labelledby={`${id}-measured`} className={styles.details}>
      <div>
        <h2 id={`${id}-measured`}>What we measured</h2>
        <table>
          <caption className={styles.hidden}>{file.title}, before and after the fix</caption>
          <thead>
            <tr>
              <th scope="col">Check</th>
              <th scope="col">Before</th>
              <th scope="col">After</th>
            </tr>
          </thead>
          <tbody>
            {results(file).map((r) => (
              <tr key={r.label}>
                <th scope="row">{r.label}</th>
                <td>{r.before}</td>
                <td>{r.after}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className={styles.downloads}>
          <li>
            <a href={file.before.pdf} download>
              Download the original
            </a>{" "}
            <span>PDF, {file.before.kb} KB</span>
          </li>
          <li>
            <a href={file.after.pdf} download>
              Download the fixed file
            </a>{" "}
            <span>PDF, {file.after.kb} KB</span>
          </li>
          <li>
            <a href={file.source}>See where it was published</a>
          </li>
        </ul>
      </div>
      <div>
        <h2>What needed judgment</h2>
        <p>Software does the first pass. These points were corrected after it:</p>
        <ul className={styles.corrections}>
          {file.corrections.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
        <p className={styles.status}>
          {file.personChecked ? (
            <>
              <strong>Checked by a person</strong> from start to end on {file.personChecked}.
            </>
          ) : (
            <>
              <strong>Waiting for a person&apos;s check.</strong> Nobody has read this fixed file from start
              to end yet. We do that for every client&apos;s file before it goes back.
            </>
          )}
        </p>
      </div>
    </section>
  );
}
