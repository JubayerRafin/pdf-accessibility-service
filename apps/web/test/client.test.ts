import { describe, expect, it } from "vitest";

import { changes, formatBytes, isUploadable, statusLine, tokenFromHash } from "../src/lib/client/format";
import type { ClientFile } from "../src/lib/client/types";

const file = (over: Partial<ClientFile> = {}): ClientFile => ({
  id: "1",
  name: "Minutes.pdf",
  status: "waiting",
  status_text: "Waiting in line",
  pages: null,
  queue_position: null,
  step: null,
  report: null,
  created_at: "2026-12-20T10:00:00Z",
  updated_at: "2026-12-20T10:00:00Z",
  ...over,
});

describe("upload page helpers", () => {
  it("reads the access code from an access link only", () => {
    expect(tokenFromHash("#access=pk_abcdefghijklmnopqrstu")).toBe("pk_abcdefghijklmnopqrstu");
    expect(tokenFromHash("#x=1&access=pk_abcdefghijklmnopqrstu")).toBe("pk_abcdefghijklmnopqrstu");
    expect(tokenFromHash("#access=pk_short")).toBe("");
    expect(tokenFromHash("#access=javascript:alert(1)")).toBe("");
    expect(tokenFromHash("")).toBe("");
  });

  it("accepts PDFs and ZIPs by name, before the server checks the content", () => {
    expect(isUploadable("Report.PDF")).toBe("pdf");
    expect(isUploadable("batch.zip")).toBe("zip");
    expect(isUploadable("letter.docx")).toBe("docx");
    expect(isUploadable("old letter.doc")).toBeNull();
  });

  it("says where a file is", () => {
    expect(statusLine(file({ queue_position: 1 }))).toBe("Waiting in line: next");
    expect(statusLine(file({ queue_position: 4 }))).toBe("Waiting in line: number 4");
    expect(statusLine(file({ status: "fixing", step: "Adding tags" }))).toBe("Being fixed: adding tags");
    expect(statusLine(file({ status: "ready", status_text: "Ready to download" }))).toBe("Ready to download");
  });

  it("announces only files whose state changed", () => {
    const before = [file(), file({ id: "2", name: "Agenda.pdf", status: "in_review" })];
    const after = [file({ status: "in_review" }), file({ id: "2", name: "Agenda.pdf", status: "ready" })];
    expect(changes(before, after)).toEqual([
      "Minutes.pdf is fixed and a person is checking it.",
      "Agenda.pdf is ready to download.",
    ]);
    expect(changes(after, after)).toEqual([]);
  });

  it("formats sizes", () => {
    expect(formatBytes(200)).toBe("1 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });
});
