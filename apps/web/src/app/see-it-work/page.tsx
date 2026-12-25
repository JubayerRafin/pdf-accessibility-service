import type { Metadata } from "next";

import styles from "@/components/demo/demo.module.css";
import { Player } from "@/components/demo/Player";
import { CONTACT_EMAIL, DEMO_FILES } from "@/lib/see-it-work";
import { SITE_URL } from "@/lib/site";

const TITLE = "Hear a PDF before and after the fix";
const DESCRIPTION =
  "Play what a screen reader gets from real US government PDFs, before and after we fixed them. Read along, see the measured results and download both files.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: TITLE,
  description: DESCRIPTION,
  alternates: { canonical: "/see-it-work" },
  openGraph: { type: "website", title: TITLE, description: DESCRIPTION, url: "/see-it-work" },
};

export default function SeeItWork() {
  const mail = `mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent("Free first file")}`;
  return (
    <div className={styles.root}>
      <div className={styles.hero}>
        <div className={styles.wrap}>
          <div className={styles.heroText}>
            <h1>Hear a PDF before and after the fix.</h1>
            <p>
              Three public files from the US Congress. Pick one, press play, and hear what a screen reader has
              to work with.
            </p>
          </div>
        </div>
      </div>
      <div className={`${styles.wrap} ${styles.main}`}>
        <Player files={DEMO_FILES} />
      </div>

      <section aria-labelledby="made-title" className={styles.band}>
        <div className={`${styles.wrap} ${styles.how}`}>
          <h2 id="made-title">How the sound was made</h2>
          <div>
            <p>
              The words are the PDF&apos;s own text. Announcements such as “Heading level 1” come from its
              tags, by the same rules before and after. Where a file has no tags, you hear its text in the
              order Chrome&apos;s PDF reader finds it. A computer voice, Kokoro, read it all.
            </p>
            <p>
              This is not a recording of NVDA, JAWS or VoiceOver. Each of them has its own wording, and some
              guess at headings and lists when a file has none, so the same file can sound different in yours.
            </p>
            <p>
              A low count of failed rules doesn&apos;t prove that a file works for every reader. Reading
              order, picture descriptions and meaning still need a person.
            </p>
          </div>
        </div>
      </section>

      <section aria-labelledby="send-title" className={`${styles.wrap} ${styles.send}`}>
        <h2 id="send-title">Hear one of your own files</h2>
        <p>
          Send us one PDF. We fix it, a person checks it, and you get it back with a report of what changed.
          Your first file is free, up to 10 pages.
        </p>
        <p className={styles.sendRow}>
          <a className={styles.button} href={mail}>
            Send us a PDF
          </a>
          <span>or write to {CONTACT_EMAIL}</span>
        </p>
      </section>
    </div>
  );
}
