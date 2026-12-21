import { readFileSync } from "node:fs";
import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// Against a real running engine (see deploy/README.md), not a stand-in. Skipped unless
// LIVE_ACCESS_CODE and LIVE_REVIEWER_TOKEN are set:
//   LIVE_ACCESS_CODE=pk_... LIVE_REVIEWER_TOKEN=... pnpm test:e2e e2e/live.spec.ts --project desktop
// CI runs it against the whole Docker stack behind Caddy, site and API on one address:
//   BASE_URL=http://localhost NEXT_PUBLIC_ENGINE_URL=http://localhost ...
const CODE = process.env.LIVE_ACCESS_CODE ?? "";
const REVIEWER = process.env.LIVE_REVIEWER_TOKEN ?? "";
const ENGINE = process.env.NEXT_PUBLIC_ENGINE_URL ?? "http://localhost:8000";
const SAMPLE = path.resolve(process.cwd(), "../../docs/showcase/before/Agenda-03-19-2024.pdf");

test.skip(!CODE || !REVIEWER, "needs a running engine: set LIVE_ACCESS_CODE and LIVE_REVIEWER_TOKEN");

test("live: upload, fix on the engine, approve, download", async ({ page, request }) => {
  test.setTimeout(240_000);
  await page.goto(`/upload#access=${CODE}`);
  await page.getByLabel(/I agree to upload these files/).check();
  await page.locator('input[type="file"]').setInputFiles({
    name: "Agenda March 2024.pdf",
    mimeType: "application/pdf",
    buffer: readFileSync(SAMPLE),
  });
  const row = page.getByRole("listitem").filter({ hasText: "Agenda March 2024.pdf" }).last();
  await expect(row.getByText("A person is checking the fixed file")).toBeVisible({ timeout: 180_000 });

  // the reviewer's part, through the review API
  const h = { "X-Reviewer-Token": REVIEWER };
  const queue = await (await request.get(`${ENGINE}/v1/review/queue`, { headers: h })).json();
  const item = queue.find((q: { file_name: string }) => q.file_name === "Agenda March 2024.pdf");
  const payload = await (await request.get(`${ENGINE}/v1/review/jobs/${item.id}`, { headers: h })).json();
  const figures = (payload.plan?.pages ?? []).flatMap((p: { blocks: { id: string; role: string }[] }) =>
    p.blocks.filter((b) => b.role === "figure").map((b) => ({ id: b.id, alt: "Logo of the town" })),
  );
  if (payload.plan)
    expect(
      (
        await request.put(`${ENGINE}/v1/review/jobs/${item.id}/plan`, {
          headers: h,
          data: { blocks: figures, confirm_all: true },
        })
      ).ok(),
    ).toBe(true);
  const decided = await request.post(`${ENGINE}/v1/jobs/${item.id}/review`, {
    headers: h,
    data: { approved: true, reviewer: "live test", note: "" },
  });
  expect(decided.ok()).toBe(true);

  await expect(row.getByText("Ready to download")).toBeVisible({ timeout: 30_000 });
  await row.getByText("What changed and what to check").click();
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);

  const download = page.waitForEvent("download");
  await row.getByRole("button", { name: "Download fixed PDF: Agenda March 2024.pdf" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe("Agenda March 2024-accessible.pdf");
  expect(
    readFileSync((await file.path())!)
      .subarray(0, 5)
      .toString(),
  ).toBe("%PDF-");
  await page.screenshot({ path: "test-results/live-ready.png", fullPage: true });
});

test("live: a reviewer checks and releases a file in the console", async ({ page, request }) => {
  test.setTimeout(300_000);
  const h = { "X-Reviewer-Token": REVIEWER };
  await page.goto(`/upload#access=${CODE}`);
  await page.getByLabel(/I agree to upload these files/).check();
  await page
    .locator('input[type="file"]')
    .setInputFiles({
      name: "Agenda for review.pdf",
      mimeType: "application/pdf",
      buffer: readFileSync(SAMPLE),
    });
  const row = page.getByRole("listitem").filter({ hasText: "Agenda for review.pdf" }).last();
  await expect(row.getByText("A person is checking the fixed file")).toBeVisible({ timeout: 180_000 });

  const queue = await (await request.get(`${ENGINE}/v1/review/queue`, { headers: h })).json();
  const item = queue.find((q: { file_name: string }) => q.file_name === "Agenda for review.pdf");
  expect(item).toBeTruthy();
  // pictures get a description through the API; everything else is done on the pages
  const payload = await (await request.get(`${ENGINE}/v1/review/jobs/${item.id}`, { headers: h })).json();
  const figures = (payload.plan?.pages ?? []).flatMap((p: { blocks: { id: string; role: string }[] }) =>
    p.blocks.filter((b) => b.role === "figure").map((b) => ({ id: b.id, alt: "Logo of the town" })),
  );
  if (figures.length)
    expect(
      (
        await request.put(`${ENGINE}/v1/review/jobs/${item.id}/plan`, {
          headers: h,
          data: { blocks: figures },
        })
      ).ok(),
    ).toBe(true);

  const review = await page.context().newPage();
  await review.goto("/review");
  await review.getByLabel("Reviewer token").fill(REVIEWER);
  await review.getByRole("button", { name: "Show waiting files" }).click();
  await review.getByRole("button", { name: `Review file ${item.id.slice(0, 8)}` }).click();
  await expect(review.getByText(/Agenda for review\.pdf/).first()).toBeVisible();
  // the file opens after its payload loads: wait for the last step's button (or the step itself)
  const steps = review.getByRole("button", { name: /Check and approve/ });
  const readAloud = review.getByText("Read it as a screen reader will");
  await expect(steps.or(readAloud).first()).toBeVisible({ timeout: 120_000 });
  if (await steps.count()) await steps.first().click();
  await readAloud.click();
  await expect(review.getByRole("list", { name: "What stands out" })).toBeVisible({ timeout: 60_000 });
  await expect(review.getByText(/Congressional Data Task Force/i).first()).toBeVisible();
  const axe = await new AxeBuilder({ page: review })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);
  const confirm = review.getByLabel("I looked at every flagged item on screen");
  if (await confirm.count()) {
    await confirm.check();
    await review.getByRole("button", { name: "Mark flagged items as checked" }).click();
    await expect(review.getByText("All items marked as checked.")).toBeVisible({ timeout: 120_000 });
  }
  await review.getByLabel("Your name").fill("CI reviewer");
  await review.getByRole("button", { name: "Approve and release" }).click();
  await expect(review.getByRole("heading", { name: "Waiting for review" })).toBeVisible({ timeout: 60_000 });

  await expect(row.getByText("Ready to download")).toBeVisible({ timeout: 60_000 });
});
