import data from "@/content/see-it-work.json";

/** Words a screen reader adds ("say") and words that are in the PDF ("text"). */
export type Part = { say: string } | { text: string };

export type SpokenLine = {
  parts: Part[];
  /** where it is on the page picture, in percent: left, top, width, height; empty for the title */
  box: number[];
  /** second at which it starts in the audio file */
  at: number;
};

export type Version = {
  pdf: string;
  kb: number;
  score: number;
  failedRules: number;
  tagged: boolean;
  language: string;
  headings: number;
  lists: number;
  audio: { src: string; seconds: number };
  lines: SpokenLine[];
};

type Generated = {
  slug: string;
  source: string;
  publisher: string;
  pages: number;
  picture: { src: string; width: number; height: number };
  pixelsChanged: number;
  corrections: string[];
  before: Version;
  after: Version;
};

type Written = {
  title: string;
  note: string;
  /** what to notice, in one or two sentences */
  listenBefore: string;
  listenAfter: string;
  /**
   * The day a person finished checking the fixed file from start to end, like "January 3, 2027".
   * While it is null the page says that this check is still to come. Set it only after the check.
   */
  personChecked: string | null;
};

/** The parts of the page a person writes. Everything else comes from eval/scripts/see_it_work.py. */
const WRITTEN: Record<string, Written> = {
  "agenda-december-2026": {
    title: "Agenda with broken words",
    note: "Congressional Data Task Force, December 2026. 1 page.",
    listenBefore:
      "Words like “Legislative” come out broken, because the font has no text behind its joined “ti”. Nothing says which lines are headings or lists.",
    listenAfter: "The words are whole, and every heading and list is announced.",
    personChecked: null,
  },
  "agenda-march-2024": {
    title: "Agenda with no structure",
    note: "Congressional Data Task Force, March 2024. 1 page.",
    listenBefore:
      "Every line sounds the same. Nothing says that “Agenda” starts a section, or that items a to e belong to item 4.",
    listenAfter:
      "Headings are announced. Items a to e are lists inside items 4 and 5, and each list says how long it is.",
    personChecked: null,
  },
  "report-excerpt": {
    title: "Report with faulty tags",
    note: "Excerpt on data governance, 2023. 2 pages; you hear page 1.",
    listenBefore:
      "This file had tags, but the title isn't a heading, the first heading is level 3, the next one is empty, and there are blank stops.",
    listenAfter: "The title is the main heading, the levels follow from it, and the empty stops are gone.",
    personChecked: null,
  },
};

export type DemoFile = Generated & Written;

export const DEMO_FILES: DemoFile[] = (data.files as unknown as Generated[]).map((f) => {
  const written = WRITTEN[f.slug];
  if (!written) throw new Error(`see-it-work: no text for ${f.slug}`);
  return { ...f, ...written };
});

export const CONTACT_EMAIL = "hello@readablepdfs.com";

/** The line being read at a moment of the audio, or -1 before the first one. */
export function lineAt(lines: Pick<SpokenLine, "at">[], seconds: number): number {
  let found = -1;
  for (let i = 0; i < lines.length && lines[i].at <= seconds + 0.02; i++) found = i;
  return found;
}

/** 75 -> "1:15" */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export type Row = { label: string; before: string; after: string };

/** The measured results, before and after, as rows of a table. */
export function results(f: DemoFile): Row[] {
  const { before: b, after: a } = f;
  const yes = (v: boolean) => (v ? "Yes" : "No");
  const rows: Row[] = [
    {
      label: "PDF/UA rules that fail in veraPDF",
      before: String(b.failedRules),
      after: String(a.failedRules),
    },
    { label: "Score in our free checker, out of 100", before: String(b.score), after: String(a.score) },
    { label: "Has tags for a screen reader", before: yes(b.tagged), after: yes(a.tagged) },
    { label: "Headings with words in them", before: String(b.headings), after: String(a.headings) },
  ];
  // A list cut in two by a page break counts as two, so the number only helps for untagged files.
  if (!b.tagged) rows.push({ label: "Lists", before: String(b.lists), after: String(a.lists) });
  rows.push({ label: "Says what language it is in", before: yes(!!b.language), after: yes(!!a.language) });
  return rows;
}
