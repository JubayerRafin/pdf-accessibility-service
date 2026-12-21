// Shapes returned by the engine's /v1/client routes (engine/src/a11y_engine/models.py).

export interface Limits {
  max_file_mb: number;
  max_zip_mb: number;
  max_pages: number;
  max_files_per_batch: number;
  retention_days: number;
}

export interface Me {
  name: string;
  accepting: boolean;
  message: string;
  limits: Limits;
}

export type FileStatus = "waiting" | "fixing" | "in_review" | "ready" | "not_released" | "failed" | "deleted";

export interface FileReport {
  file_name: string;
  pages: number | null;
  approved_at: string | null;
  deleted_on: string | null;
  checks_before: number | null;
  checks_after: number | null;
  looks_the_same: boolean;
  changes: string[];
  still_to_check: string[];
  remaining_checks: string[];
  disclaimer: string;
  /** For a Word file: its own checks before and after, what was fixed, what is left for the author. */
  word?: {
    before: Record<string, number>;
    after: Record<string, number>;
    fixed: string[];
    left: string[];
  } | null;
}

export interface ClientFile {
  id: string;
  name: string;
  status: FileStatus;
  status_text: string;
  pages: number | null;
  queue_position: number | null;
  step: string | null;
  report: FileReport | null;
  /** A fixed Word file can be downloaded too. */
  word?: boolean;
  created_at: string;
  updated_at: string;
}

export interface BatchSummary {
  id: string;
  created_at: string;
  expires_at: string;
  deleted: boolean;
  file_count: number;
  ready: number;
  in_progress: number;
}

export interface BatchDetail extends BatchSummary {
  files: ClientFile[];
}

export interface Skipped {
  name: string;
  reason: string;
}

export interface RegisterResult {
  files: ClientFile[];
  skipped: Skipped[];
}
