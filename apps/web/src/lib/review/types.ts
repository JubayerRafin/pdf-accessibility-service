// Shapes returned by the engine's review API (engine/src/a11y_engine/models.py, structure/plan.py).

export type Role = "heading" | "paragraph" | "list_item" | "caption" | "figure" | "table" | "artifact";

export interface Block {
  id: string;
  role: Role;
  level: number | null;
  bbox: [number, number, number, number]; // PDF points, origin bottom-left
  text: string;
  artifact_kind: string | null;
  alt: string;
  alt_source: "" | "claude" | "reviewer" | "placeholder" | "author";
  /** Long description of a chart, diagram or map, read after the alt text. */
  alt_long?: string;
  /** Picture kind from the AI draft: photo, chart, logo, ... */
  alt_kind?: string;
  /** What the AI draft says a person should check. */
  alt_note?: string;
  caption: string;
  font_size?: number;
  flags: string[];
  needs_review: boolean;
  confirmed: boolean;
  table?: TableSpec | null;
  /** The reviewer split this off the start of that block. */
  split_from?: string;
}

/** One line of a block, and whether the block can be split below it. */
export interface BlockLine {
  text: string;
  can_split_after: boolean;
}

export interface SplitRequest {
  block: string;
  after: number; // the first part ends with this line, counted from 1
  role: "heading" | "paragraph";
}

export interface TableCell {
  row: number;
  col: number;
  rowspan: number;
  colspan: number;
  header: "" | "column" | "row";
  text: string;
  figure_ops: number[];
}

export interface TableSpec {
  rows: number;
  cols: number;
  header_rows: number;
  row_headers: boolean;
  header_source: string;
  cells: TableCell[];
  continues: string | null;
}

export interface PagePlan {
  index: number;
  width: number;
  height: number;
  supported: boolean;
  reason: string;
  blocks: Block[];
  order: string[];
  order_agreement: number | null;
  flags: string[];
}

export interface Plan {
  title: string;
  lang: string;
  pages: PagePlan[];
}

export interface StageSummary {
  stage: string;
  status: string;
  summary: string;
  seconds: number;
}

export interface RepairItem {
  id: string;
  kind:
    | "figure_alt"
    | "new_paragraph"
    | "new_figure"
    | "role_guess"
    | "heading_level"
    | "drawing"
    | "unreadable_page"
    | "structure_fix"
    | "new_heading";
  page: number | null;
  text: string;
  alt: string;
  alt_source: "" | "author" | "reviewer" | "placeholder" | "claude";
  alt_note?: string;
  confirmed: boolean;
  undone?: boolean; // new_heading: the reviewer kept the author's paragraph
}

// A file that already had tags: what the engine repaired (engine/src/a11y_engine/structure/retag.py).
export interface Repair {
  route: "repair" | "rebuild";
  reason: string;
  coverage: number | null;
  changes: Record<string, number>;
  kept: Record<string, number>;
  items: RepairItem[];
  reviewed_alts: Record<string, string>;
  kept_as_text?: string[];
}

export interface RepairEdits {
  alts?: Record<string, string>;
  headings?: Record<string, boolean>; // item id -> keep it as a heading (false: a paragraph again)
  confirm_all?: boolean;
}

// Fillable form fields and the names a screen reader says for them (engine/src/a11y_engine/forms/plan.py).
export interface FormWidget {
  page: number;
  bbox: [number, number, number, number];
  option: string;
  state: string;
  hidden: boolean;
}

export interface FormField {
  id: string;
  name: string;
  kind: "text" | "check" | "radio" | "choice" | "list" | "push" | "signature";
  widgets: FormWidget[];
  author_tu: string;
  label: string;
  source: "author" | "left" | "above" | "inside" | "right" | "below" | "name" | "reviewer" | "none";
  group: string;
  required: boolean;
  required_flag: boolean;
  readonly: boolean;
  flags: string[];
  needs_review: boolean;
  confirmed: boolean;
}

export interface FormPlan {
  version: number;
  xfa: boolean;
  fields: FormField[];
}

export interface FormEdits {
  names?: Record<string, string>;
  required?: Record<string, boolean>;
  confirmed?: Record<string, boolean>;
  confirm_all?: boolean;
}

/** A copy of a picture, in this file or another file of the same client (ADR 18). */
export interface SamePictureMatch {
  job_id: string;
  file_name?: string | null;
  id: string;
  page: number;
  /** That file still waits for review, so its copy can take a description. */
  editable: boolean;
  /** A person wrote or confirmed its description. */
  described: boolean;
  alt: string;
  alt_long: string;
  decorative: boolean;
}

export interface SamePicture {
  id: string;
  described: boolean;
  matches: SamePictureMatch[];
}

export interface SamePictureTarget {
  job_id: string;
  id: string;
}

export interface SamePictureCopied {
  copied: SamePictureTarget[];
  skipped: string[];
  review: ReviewPayload;
}

/** One line of the fixed file as a screen reader reads it (pilot review #7). */
export interface ReadAloudLine {
  kind: string;
  page: number | null;
  text: string;
  header: boolean;
  empty: boolean;
  depth: number;
  odd: boolean;
}

export interface ReadAloud {
  lines: ReadAloudLine[];
  truncated: boolean;
  tagged: boolean;
}

export interface ReviewPayload {
  job: {
    id: string;
    status: string;
    file_name?: string | null;
    pages: number | null;
    stages: StageSummary[];
  };
  plan: Plan | null;
  /** Pictures of this file that appear again, here or in the client's other files. */
  same_pictures?: SamePicture[];
  repair?: Repair | null;
  forms?: FormPlan | null;
  open_items: string[];
  /** Things the console cannot fix, such as fonts left not embedded. They do not block approval. */
  notes?: string[];
  verapdf_before: { failed_rules: number; passed_rules: number } | null;
  verapdf_after: { failed_rules: number; passed_rules: number } | null;
  integrity: {
    pages_with_changed_content: number[];
    pages_rendering_differently: number[];
    /** Pages where only the outlines of letters changed, because a font was embedded. */
    pages_with_new_letter_outlines?: number[];
    text_identical: boolean;
  } | null;
  identifier: string | null;
  /** Set when the client sent a Word file. */
  word?: WordReport | null;
  stages: StageSummary[];
}

export interface QueueItem {
  id: string;
  file_name?: string | null; // the client's name for the file (online orders)
  pages: number | null;
  created_at: string;
  tagged: boolean;
  open_items: number;
}

/** A file the client was told someone would look at: a failed run or a file not released. */
export interface AttentionItem {
  id: string;
  file_name?: string | null;
  client?: string | null;
  pages: number | null;
  status: "failed" | "rejected";
  reason: string;
  updated_at: string;
  expires_at?: string | null;
}

export interface BlockEdit {
  id: string;
  role?: Role;
  level?: number;
  alt?: string;
  alt_long?: string;
  decorative?: boolean;
  confirmed?: boolean;
  header_rows?: number;
  row_headers?: boolean;
}

export interface PlanEdits {
  blocks?: BlockEdit[];
  order?: Record<number, string[]>;
  join?: string[]; // split-off blocks to put back
  title?: string;
  lang?: string;
  confirm_all?: boolean;
}

/** One finding of the Word checks (engine/src/a11y_engine/word/check.py). */
export interface WordFinding {
  id: string;
  rule: string;
  severity: "error" | "warning" | "tip";
  words: string;
  where: string;
  detail: string;
  fixed: boolean;
  needs_review: boolean;
  fix: string;
  confirmed: boolean;
}

export interface WordPicture {
  index: number;
  kind: string;
  alt: string;
  decorative: boolean;
  needs_alt: boolean;
  image_part: string | null;
  near_text: string;
}

export interface WordTable {
  index: number;
  rows: number;
  cols: number;
  header: boolean;
  first_row: string[];
}

/** A file that came as a Word document (ADR 22): what its checks found and what was fixed. */
export interface WordReport {
  before: WordFinding[];
  counts_before: Record<"error" | "warning" | "tip", number>;
  counts_after: Record<"error" | "warning" | "tip", number>;
  title: string;
  language: string;
  pictures: WordPicture[];
  tables: WordTable[];
  notes: string[];
}

export interface WordEdits {
  title?: string;
  language?: string;
  pictures?: { index: number; alt?: string; decorative?: boolean }[];
  tables?: { index: number; header: boolean }[];
  confirm?: string[];
}
