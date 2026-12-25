import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const URL = "/see-it-work";

async function axe(page: Page) {
  const r = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

const playing = (page: Page) => page.getByRole("button", { name: "Pause" });
const clock = (page: Page) => page.getByText(/^(Time: )?\d+:\d\d of \d+:\d\d$/);

/** A second of silence, to reach the end of a sound without waiting a minute. */
function silence(): Buffer {
  const b = Buffer.alloc(44 + 16000);
  b.write("RIFF", 0);
  b.writeUInt32LE(36 + 16000, 4);
  b.write("WAVEfmt ", 8);
  b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22);
  b.writeUInt32LE(8000, 24);
  b.writeUInt32LE(16000, 28);
  b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34);
  b.write("data", 36);
  b.writeUInt32LE(16000, 40);
  return b;
}
const transcript = (page: Page) => page.getByRole("region", { name: /What a screen reader gets/ });

for (const motion of ["no-preference", "reduce"] as const) {
  test(`see it work: no axe violations before, while and after playing (motion: ${motion})`, async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: motion });
    await page.goto(URL);
    expect(await axe(page)).toEqual([]);
    await page.getByRole("radio", { name: "After the fix" }).check();
    await page.getByRole("button", { name: "Play the fixed file" }).click();
    await expect(page.locator("li[data-current]")).toContainText("Title");
    expect(await axe(page)).toEqual([]);
    await page.getByRole("button", { name: "Stop" }).click();
    await page.getByRole("radio", { name: /Report with faulty tags/ }).check();
    expect(await axe(page)).toEqual([]);
  });
}

test("see it work: no sideways scrolling", async ({ page }) => {
  await page.goto(URL);
  for (const file of await page.getByRole("radio", { name: /page/ }).all()) {
    await file.check();
    const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(over).toBeLessThanOrEqual(0);
  }
});

test("see it work: nothing plays or downloads its sound until the visitor asks", async ({ page }) => {
  const sounds: string[] = [];
  page.on("request", (r) => r.url().endsWith(".mp3") && sounds.push(r.url()));
  await page.goto(URL);
  await page.waitForTimeout(1500);
  await expect(playing(page)).toHaveCount(0);
  expect(sounds).toEqual([]);
});

test("see it work: play marks the words and their place, pause holds, stop goes back", async ({ page }) => {
  await page.goto(URL);
  await page.getByRole("button", { name: "Play the original" }).click();
  await expect(page.locator("li[data-current]")).toContainText("CDTF-agenda-December-3-2026.pdf");
  await expect(page.getByTestId("marker")).toHaveCount(0); // the file name is not on the page
  await expect(page.getByTestId("marker")).toBeVisible({ timeout: 15_000 });
  await expect(page.locator("li[data-current]")).toContainText("CONGRESSIONAL DATA TASK FORCE");
  await playing(page).click();
  const held = await clock(page).textContent();
  await page.waitForTimeout(1200);
  await expect(clock(page)).toHaveText(held!);
  await expect(page.locator("li[data-current]")).toHaveCount(1);
  await page.getByRole("button", { name: "Play the original" }).click(); // goes on from there
  await expect(clock(page)).not.toHaveText(held!, { timeout: 5_000 });
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(clock(page)).toContainText("0:00 of");
  await expect(page.locator("li[data-current]")).toHaveCount(0);
});

test("see it work: changing the version or the file stops the sound", async ({ page }) => {
  await page.goto(URL);
  await page.getByRole("button", { name: "Play the original" }).click();
  await expect(page.locator("li[data-current]")).toHaveCount(1);
  await page.getByRole("radio", { name: "After the fix" }).check();
  await expect(playing(page)).toHaveCount(0);
  await expect(page.locator("li[data-current]")).toHaveCount(0);
  await expect(transcript(page)).toContainText("Heading level 2 Agenda");
  await page.getByRole("radio", { name: /Agenda with no structure/ }).check();
  await expect(transcript(page)).toContainText("Tuesday, March 19, 2024");
  await expect(page.getByRole("button", { name: "Play the fixed file" })).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: "play the sound" })).toHaveCount(0);
});

test("see it work: the end of the sound resets the player", async ({ page }) => {
  await page.route("**/*.mp3", (r) => r.fulfill({ contentType: "audio/wav", body: silence() }));
  await page.goto(URL);
  await page.getByRole("button", { name: "Play the original" }).click();
  await expect(page.locator("li[data-current]")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Play the original" })).toBeVisible();
  await expect(page.locator("li[data-current]")).toHaveCount(0);
});

test("see it work: works with the keyboard only", async ({ page, isMobile }) => {
  test.skip(isMobile, "keyboard test runs on desktop");
  await page.goto(URL);
  await page.locator("main").focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("radio", { name: /Agenda with broken words/ })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("radio", { name: /Agenda with no structure/ })).toBeChecked();
  await page.keyboard.press("Tab");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("radio", { name: "After the fix" })).toBeChecked();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Play the fixed file" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("li[data-current]")).toHaveCount(1);
  await expect(playing(page)).toBeFocused();
  await page.keyboard.press("Space");
  await expect(page.getByRole("button", { name: "Play the fixed file" })).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(transcript(page)).toBeFocused(); // so the arrow keys can scroll it
});

test("see it work: says so when the sound can't be played", async ({ page }) => {
  await page.route("**/*.mp3", (r) => r.abort());
  await page.goto(URL);
  await page.getByRole("button", { name: "Play the original" }).click();
  await expect(page.getByText("This browser couldn't play the sound.")).toBeVisible();
});

test("see it work: stop wins over a sound that is still loading", async ({ page }) => {
  await page.route("**/*.mp3", async (r) => {
    await new Promise((done) => setTimeout(done, 800));
    await r.fulfill({ contentType: "audio/wav", body: silence() });
  });
  await page.goto(URL);
  await page.getByRole("button", { name: "Play the original" }).click();
  await expect(page.getByText("Loading the sound…")).toBeVisible();
  await page.getByRole("button", { name: "Stop" }).click();
  await page.waitForTimeout(1200);
  await expect(playing(page)).toHaveCount(0);
  await expect(page.locator("li[data-current]")).toHaveCount(0);
});

test("see it work: both PDFs and the contact address are there for every file", async ({ page, request }) => {
  await page.goto(URL);
  for (const file of await page.getByRole("radio", { name: /page/ }).all()) {
    await file.check();
    for (const name of ["Download the original", "Download the fixed file"]) {
      const href = await page.getByRole("link", { name }).getAttribute("href");
      const r = await request.get(href!);
      expect(r.status()).toBe(200);
      expect((await r.body()).subarray(0, 5).toString()).toBe("%PDF-");
    }
  }
  await expect(page.getByRole("link", { name: "Send us a PDF" })).toHaveAttribute(
    "href",
    /^mailto:hello@readablepdfs\.com/,
  );
});

test("see it work: controls are big enough to tap", async ({ page, isMobile }) => {
  test.skip(!isMobile, "tap targets are checked on the phone");
  await page.goto(URL);
  for (const name of [/^Play/, "Stop"]) {
    const box = await page.getByRole("button", { name }).boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(44);
  }
  for (const radio of await page.getByRole("radio").all())
    expect((await radio.boundingBox())!.height).toBeGreaterThanOrEqual(44);
});

test("see it work: the words are in the page without JavaScript", async ({ browser }) => {
  const ctx = await browser.newContext({ javaScriptEnabled: false });
  const page = await ctx.newPage();
  await page.goto(URL);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("LegislaƟve Branch XML Technical Working Group")).toBeAttached();
  await ctx.close();
});
