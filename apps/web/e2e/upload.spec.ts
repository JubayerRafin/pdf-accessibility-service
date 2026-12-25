import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";

// The upload page talks to the engine API. These tests stand in for the engine.
const ENGINE = "http://localhost:8000";
const TOKEN = "pk_test_token_abcdefghijklmnop";
const BATCH = "b0000000-0000-4000-8000-000000000001";
const FILE = "f0000000-0000-4000-8000-000000000001";

const me = {
  name: "Riverside Library",
  accepting: true,
  message: "",
  limits: { max_file_mb: 50, max_zip_mb: 200, max_pages: 500, max_files_per_batch: 50, retention_days: 7 },
};

const file = (status: string, extra = {}) => ({
  id: FILE,
  name: "Annual report.pdf",
  status,
  status_text: status === "ready" ? "Ready to download" : "Waiting in line",
  pages: 12,
  queue_position: status === "waiting" ? 1 : null,
  step: null,
  report:
    status === "ready"
      ? {
          file_name: "Annual report.pdf",
          pages: 12,
          approved_at: "2026-12-20T12:00:00Z",
          deleted_on: "2026-12-27",
          checks_before: 9,
          checks_after: 0,
          looks_the_same: true,
          changes: ["Added tags so screen readers can tell the parts of the document apart: 4 headings"],
          still_to_check: ["Check that text and background colours have enough contrast."],
          remaining_checks: [],
          disclaimer: "This report describes the changes we made and the automated checks we ran.",
        }
      : null,
  created_at: "2026-12-20T10:00:00Z",
  updated_at: "2026-12-20T10:00:00Z",
  ...extra,
});

const batch = (status: string) => ({
  id: BATCH,
  created_at: "2026-12-20T10:00:00Z",
  expires_at: "2026-12-27T10:00:00Z",
  deleted: false,
  file_count: 1,
  ready: status === "ready" ? 1 : 0,
  in_progress: status === "ready" ? 0 : 1,
  files: [file(status)],
});

const summary = (b: ReturnType<typeof batch>) => {
  const copy: Partial<ReturnType<typeof batch>> = { ...b };
  delete copy.files;
  return copy;
};

async function engine(page: Page, calls: string[]) {
  let polls = 0;
  let sent = false;
  await page.route(`${ENGINE}/**`, async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    const p = url.pathname;
    calls.push(`${req.method()} ${p}`);
    const json = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (p.startsWith("/v1/uploads/") && req.method() === "PUT") return route.fulfill({ status: 204 });
    if (p.startsWith("/v1/files/"))
      return route.fulfill({
        status: 200,
        contentType: "application/pdf",
        headers: { "Content-Disposition": 'attachment; filename="Annual report-accessible.pdf"' },
        body: "%PDF-1.7\n",
      });
    if (req.headers()["authorization"] !== `Bearer ${TOKEN}`)
      return json({ detail: "This access link is not valid or has expired." }, 401);
    if (p === "/v1/client/me") return json(me);
    if (p === "/v1/client/batches" && req.method() === "GET") {
      return json(sent ? [summary(batch(polls > 0 ? "ready" : "waiting"))] : []);
    }
    if (p === "/v1/client/batches" && req.method() === "POST") {
      return json(summary(batch("waiting")), 201);
    }
    if (p.endsWith("/uploads"))
      return json({
        upload_key: "uploads/abcdefghijkl.pdf",
        upload_url: `${ENGINE}/v1/uploads/uploads/abcdefghijkl.pdf?expires=1&sig=x`,
        expires_at: 1,
        max_bytes: 1,
      });
    if (p.endsWith("/files") && req.method() === "POST") {
      sent = true;
      return json({ files: [file("waiting")], skipped: [{ name: "notes.txt", reason: "Not a PDF." }] }, 201);
    }
    if (p === `/v1/client/batches/${BATCH}`) {
      const b = batch(polls > 0 ? "ready" : "waiting");
      polls += 1;
      return json(b);
    }
    if (p.endsWith("/download") || p.endsWith("/report") || p.endsWith("/archive"))
      return json({ url: `${ENGINE}/v1/files/outputs/abcdefghijkl.pdf?expires=1&sig=x`, expires_at: 1 });
    return json({ detail: "not mocked" }, 404);
  });
}

async function axe(page: Page) {
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

test("focus moves to the sent batch even when the browser draws no frame in time", async ({ page }) => {
  // a busy computer: animation frames asked for never come
  await page.addInitScript(() => {
    window.requestAnimationFrame = () => 0;
  });
  await engine(page, []);
  await page.goto(`/upload#access=${TOKEN}`);
  await page.getByLabel(/I agree to upload these files/).check();
  await page.locator('input[type="file"]').setInputFiles({
    name: "Annual report.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.7\n"),
  });
  await expect(page.getByRole("heading", { name: /Batch sent/ })).toBeFocused();
});

test("a pilot client sends a PDF, follows it and downloads the fixed file", async ({ page }) => {
  const calls: string[] = [];
  await engine(page, calls);
  await page.goto(`/upload#access=${TOKEN}`);
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await expect(page).toHaveURL(/\/upload$/); // the code leaves the address bar
  await expect(page.getByText("Nothing sent yet.")).toBeVisible();
  expect(await axe(page)).toEqual([]);

  // consent comes first
  const input = page.locator('input[type="file"]');
  const pdf = { name: "Annual report.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7\n") };
  await input.setInputFiles(pdf);
  await expect(page.getByRole("main").getByRole("alert")).toContainText("tick the box");
  await page.getByLabel(/I agree to upload these files/).check();
  await input.setInputFiles(pdf);

  await expect(page.getByRole("heading", { name: /Batch sent/ })).toBeFocused();
  await expect(page.getByText("Waiting in line: next")).toBeVisible();
  await expect(page.getByText("notes.txt")).toBeVisible();
  expect(calls).toEqual(
    expect.arrayContaining([
      "POST /v1/client/batches",
      `POST /v1/client/batches/${BATCH}/uploads`,
      "PUT /v1/uploads/uploads/abcdefghijkl.pdf",
      `POST /v1/client/batches/${BATCH}/files`,
    ]),
  );
  expect(await axe(page)).toEqual([]);

  // the page follows the batch by itself and says when the file is ready
  await expect(page.getByRole("main").getByRole("status")).toHaveText(
    "Annual report.pdf is ready to download.",
    {
      timeout: 15_000,
    },
  );
  await page.getByText("What changed and what to check").click();
  await expect(page.getByText("Automated checks failing: 9 before, 0 now.")).toBeVisible();
  expect(await axe(page)).toEqual([]);

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download fixed PDF: Annual report.pdf" }).click();
  expect((await download).suggestedFilename()).toBe("Annual report-accessible.pdf");
});

test("a wrong access code is refused with a clear message", async ({ page }) => {
  await engine(page, []);
  await page.goto("/upload");
  await expect(page.getByRole("heading", { name: "Send PDFs and Word files to be fixed" })).toBeVisible();
  expect(await axe(page)).toEqual([]);
  await page.getByLabel("Access code").fill("pk_wrong_code_000000000000");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(
    "This access link is not valid or has expired.",
  );
  expect(await axe(page)).toEqual([]);
});
