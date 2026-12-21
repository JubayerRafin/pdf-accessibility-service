export type Status = "pass" | "warn" | "fail" | "na" | "unknown";

export type CheckId =
  | "tagged"
  | "text"
  | "unicode"
  | "title"
  | "displayTitle"
  | "metadata"
  | "lang"
  | "contentTagged"
  | "suspects"
  | "alt"
  | "headings"
  | "headingOrder"
  | "roles"
  | "lists"
  | "tables"
  | "tableStructure"
  | "tableScope"
  | "linkTags"
  | "linkText"
  | "bookmarks"
  | "tabOrder"
  | "formFields"
  | "formTags"
  | "fonts"
  | "permissions";

export type Group = "basics" | "structure" | "content" | "navigation" | "forms";

export interface CheckCopy {
  label: string;
  why: string;
  fix: string;
  group: Group;
  /** Related WCAG 2.1 success criteria and PDF/UA-1 clauses, for people who want the source. */
  refs: string;
}

export interface CheckResult extends CheckCopy {
  id: CheckId;
  status: Status;
  detail: string;
  weight: number;
}

/** Facts read from the file structure (pdf-lib). */
export interface StructureFacts {
  encrypted: boolean;
  accessibilityAllowed: boolean;
  marked: boolean;
  suspects: boolean;
  hasRoot: boolean;
  lang: string;
  displayDocTitle: boolean;
  hasOutline: boolean;
  hasXmp: boolean;
  infoTitle: string;
  roles: Record<string, number>;
  customUnmapped: string[];
  headings: number[];
  figures: number;
  figuresNoAlt: number;
  formulas: number;
  formulasNoAlt: number;
  tables: number;
  tablesWithoutTH: number;
  tablesBadStructure: number;
  th: number;
  thNoScope: number;
  lists: number;
  listsBadStructure: number;
  linkElements: number;
  nodes: number;
  truncated: boolean;
  pagesWithAnnots: number;
  pagesAnnotsNoTabs: number;
  linkAnnots: number;
  linkAnnotsNoContents: number;
  linkAnnotsUntagged: number;
  widgets: number;
  widgetsUntagged: number;
  fields: number;
  fieldsNoTU: number;
  pagesWithContent: number;
  pagesUntagged: number;
  /** MCIDs the structure tree points to, as "12 0 R:3" (page object and MCID). */
  structMcids: Set<string>;
  /** The subset of structMcids inside a Figure. Their text is replaced by the figure's alt text. */
  figureMcids: Set<string>;
  fonts: number;
  fontsNotEmbedded: number;
  fontNamesNotEmbedded: string[];
  pageCount: number;
  /** Which reader produced these facts. pdf.js is the backup for files pdf-lib can't open. */
  source: StructureSource;
  /** Checks the reader could not answer for this file. They are reported as "Could not check". */
  unavailable: CheckId[];
}

export type StructureSource = "pdf-lib" | "pdf.js" | "pdf-lib+pdf.js";

/** Facts read from the page content (pdf.js). */
export interface ContentFacts {
  title: string;
  pdfua: string;
  producer: string;
  xmpTitle: string;
  marked: boolean | null;
  total: number;
  scanCount: number;
  chars: number;
  badChars: number;
  imagePages: number;
  imageOnlyPages: number;
  imageOnlyList: number[];
  emptyPages: number;
  images: number;
  /** Pages with content drawn outside any marked-content sequence (not tagged, not artifact). */
  unmarkedPages: number;
  unmarkedList: number[];
  /** MCIDs used in each scanned page's content, keyed by page object ("12 0 R"). */
  mcidsByPage: Record<string, number[]>;
  /** Characters of text (spaces left out) drawn inside each MCID, keyed "12 0 R:3". */
  textByMcid: Record<string, number>;
}

export interface Report {
  pages: number;
  scanned: number;
  images: number;
  producer: string;
  encrypted: boolean;
  structError: string;
  /** Which reader read the file structure, or "none" when no reader could. */
  structSource: StructureSource | "none";
  checks: CheckResult[];
  /** 0 to 100, or null when too much of the file could not be checked to give an honest score. */
  score: number | null;
  grade: string;
  /** Share of the scoring weight that was actually checked, 0 to 100. */
  coverage: number;
  counts: Record<Status, number>;
  ms: number;
}

export interface ReportError {
  error: "password" | "unreadable" | "too_large" | "too_complex";
  message: string;
  /** Technical reason, for the browser console only. */
  debug?: string;
}

export type Progress = (done: number, total: number, phase: "pages" | "structure") => void | Promise<void>;
