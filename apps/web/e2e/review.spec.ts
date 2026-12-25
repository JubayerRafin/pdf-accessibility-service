import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";

// The review console talks to the engine API. These tests stand in for the engine.
const ENGINE = "http://localhost:8000";
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);

const block = (id: string, role: string, text: string, y: number, extra = {}) => ({
  id,
  role,
  level: role === "heading" ? 1 : null,
  bbox: [72, y, 400, y + 20],
  text,
  artifact_kind: role === "artifact" ? "footer" : null,
  alt: role === "figure" ? "Description needed" : "",
  alt_source: role === "figure" ? "placeholder" : "",
  caption: role === "figure" ? "Figure 1. Visits by year." : "",
  flags: role === "figure" ? [] : [],
  needs_review: role === "figure",
  confirmed: false,
  ...extra,
});

function payload(
  openItems = ["page 1: picture p1-f1 has no description"],
  figure: object = {},
  extra: object = {},
) {
  return {
    job: { id: "0f1e2d3c-aaaa-bbbb-cccc-000000000001", status: "awaiting_review", pages: 1, stages: [] },
    plan: {
      title: "",
      lang: "",
      pages: [
        {
          index: 0,
          width: 612,
          height: 792,
          supported: true,
          reason: "",
          blocks: [
            block("p1-b1", "heading", "Annual report", 700),
            block("p1-b2", "paragraph", "Visits grew every year.", 660),
            block("p1-f1", "figure", "", 400, figure),
            block("p1-b3", "artifact", "Page 1", 40),
          ],
          order: ["p1-b1", "p1-b2", "p1-f1"],
          order_agreement: 1,
          flags: [],
        },
      ],
    },
    open_items: openItems,
    verapdf_before: { failed_rules: 5, passed_rules: 101 },
    verapdf_after: { failed_rules: 0, passed_rules: 106 },
    integrity: { pages_with_changed_content: [], pages_rendering_differently: [], text_identical: true },
    identifier: "added after every machine-checkable rule passed",
    stages: [],
    ...extra,
  };
}

async function engine(
  page: Page,
  puts: unknown[],
  figure: object = {},
  extra: object = {},
  posts: { url: string; body: unknown }[] = [],
) {
  await page.route(`${ENGINE}/**`, async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    const json = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (req.headers()["x-reviewer-token"] !== "secret-token")
      return json({ detail: "Reviewer token missing or wrong" }, 401);
    if (url.pathname === "/v1/review/queue")
      return json([
        { id: payload().job.id, pages: 1, created_at: "2026-12-20T10:00:00Z", tagged: true, open_items: 1 },
      ]);
    if (url.pathname === "/v1/review/attention")
      return json([
        {
          id: "9a8b7c6d-0000-0000-0000-000000000000",
          file_name: "scan-of-ordinance.pdf",
          client: "Riverside Town Clerk",
          pages: 19,
          status: "failed",
          reason: "validate: 1 rule(s) newly failing (validate_failed)",
          updated_at: "2026-12-20T10:05:00Z",
          expires_at: "2026-12-27T10:05:00Z",
        },
      ]);
    if (url.pathname.endsWith("/read-aloud"))
      return json({
        tagged: true,
        truncated: false,
        lines: [
          { kind: "H1", page: 0, text: "Annual report", header: false, empty: false, depth: 0, odd: false },
          {
            kind: "P",
            page: 0,
            text: "Visits grew every year.",
            header: false,
            empty: false,
            depth: 0,
            odd: false,
          },
          { kind: "Figure", page: 0, text: "", header: false, empty: true, depth: 0, odd: false },
          {
            kind: "LI",
            page: 0,
            text: "Legisla\ufffdve updates",
            header: false,
            empty: false,
            depth: 1,
            odd: true,
          },
        ],
      });
    if (url.pathname.includes("/pages/") || url.pathname.includes("/pictures/"))
      return route.fulfill({ status: 200, contentType: "image/png", body: PNG });
    if (url.pathname.endsWith("/same-pictures")) {
      const body = req.postDataJSON();
      posts.push({ url: url.pathname, body });
      return json({ copied: body.targets, skipped: [], review: payload([], figure, extra) });
    }
    if (req.method() === "PUT") {
      puts.push(req.postDataJSON());
      return json(payload([], figure, extra));
    }
    if (url.pathname.endsWith("/review")) return json({ status: "approved" });
    return json(payload(undefined, figure, extra));
  });
}

async function axe(page: Page) {
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  return r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

test("a reviewer walks a file through the guided steps", async ({ page }) => {
  const puts: unknown[] = [];
  await engine(page, puts);
  await page.goto("/review");
  await expect(page.getByRole("heading", { name: "Review console" })).toBeVisible();
  expect(await axe(page)).toEqual([]);

  await page.getByLabel("Reviewer token").fill("secret-token");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  // a run that failed is listed too: its client was told someone would contact them
  await expect(page.getByRole("heading", { name: "Clients waiting to hear from you (1)" })).toBeVisible();
  await expect(page.getByText("scan-of-ordinance.pdf")).toBeVisible();
  await page.getByRole("button", { name: /Review file 0f1e2d3c/ }).click();
  await expect(page.getByRole("heading", { name: "Step 1: Regions" })).toBeFocused();
  expect(await axe(page)).toEqual([]);

  await page.getByRole("button", { name: "2. Reading order" }).click();
  await page.getByRole("button", { name: "Move “Annual report” later" }).click();
  await page.getByRole("button", { name: "Save reading order" }).click();
  await expect.poll(() => puts.length).toBe(1);
  expect(puts[0]).toEqual({ order: { "0": ["p1-b2", "p1-b1", "p1-f1"] } });

  await page.getByRole("button", { name: "5. Figures" }).click();
  await expect(page.getByText("Caption: Figure 1. Visits by year.")).toBeVisible();
  await page.getByLabel(/Alt text/).fill("Line chart: visits rose every year from 2023 to 2026");
  await page.getByRole("button", { name: "Save alt text" }).click();
  await expect.poll(() => puts.length).toBe(2);
  expect(puts[1]).toMatchObject({ blocks: [{ id: "p1-f1", decorative: false, confirmed: true }] });
  expect(await axe(page)).toEqual([]);

  await page.getByRole("button", { name: "6. Check and approve" }).click();
  await expect(page.getByText("5 → 0")).toBeVisible();
  await page.getByText("Read it as a screen reader will").click();
  const list = page.getByRole("list", { name: "What stands out" });
  await expect(list).toContainText("1 picture without a description");
  await expect(page.getByText("Visits grew every year.")).toBeVisible();
  await expect(
    page.getByText("no description: a screen reader says only that there is a picture"),
  ).toBeVisible();
  await expect(page.getByText("(unreadable characters)")).toBeVisible();
  await expect(page.getByText("not certified as compliant")).toBeVisible();
  expect(await axe(page)).toEqual([]);
  await page.getByRole("button", { name: "Approve and release" }).click();
  await expect(page.getByRole("heading", { name: "Waiting for review" })).toBeVisible();
});

test("an AI-drafted description is marked for checking and can be corrected", async ({ page }) => {
  const puts: unknown[] = [];
  await engine(page, puts, {
    alt: "Line chart of visits by year",
    alt_source: "claude",
    alt_kind: "chart",
    alt_long: "Visits: 2023 about 10,000; 2026 about 25,000.",
    alt_note: "the 2024 value was hard to read",
  });
  await page.goto("/review");
  await page.getByLabel("Reviewer token").fill("secret-token");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  await page.getByRole("button", { name: /Review file 0f1e2d3c/ }).click();
  await page.getByRole("button", { name: "5. Figures" }).click();
  await expect(page.getByText("The text below is an AI draft.")).toBeVisible();
  await expect(page.getByText("To check: the 2024 value was hard to read")).toBeVisible();
  await expect(page.getByLabel(/Long description/)).toHaveValue(
    "Visits: 2023 about 10,000; 2026 about 25,000.",
  );
  expect(await axe(page)).toEqual([]);
  await page.getByLabel(/Long description/).fill("Visits: 2023 10,000; 2024 15,000; 2026 25,000.");
  await page.getByRole("button", { name: "Save alt text" }).click();
  await expect.poll(() => puts.length).toBe(1);
  expect(puts[0]).toMatchObject({
    blocks: [
      {
        id: "p1-f1",
        alt: "Line chart of visits by year",
        alt_long: "Visits: 2023 10,000; 2024 15,000; 2026 25,000.",
        confirmed: true,
      },
    ],
  });
});

const match = (job_id: string, id: string, page: number, more: object = {}) => ({
  job_id,
  file_name: job_id === JOB ? null : "Notice of hearing.pdf",
  id,
  page,
  editable: true,
  described: false,
  alt: "",
  alt_long: "",
  decorative: false,
  ...more,
});
const JOB = "0f1e2d3c-aaaa-bbbb-cccc-000000000001";
const OTHER = "0f1e2d3c-aaaa-bbbb-cccc-000000000002";

test("a picture described in another file can take that description", async ({ page }) => {
  const posts: { url: string; body: unknown }[] = [];
  const same = [
    {
      id: "p1-f1",
      described: false,
      matches: [match(OTHER, "p1-f3", 0, { described: true, alt: "Seal of the City of Riverside" })],
    },
  ];
  await engine(page, [], {}, { same_pictures: same }, posts);
  await page.goto("/review");
  await page.getByLabel("Reviewer token").fill("secret-token");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  await page.getByRole("button", { name: /Review file 0f1e2d3c/ }).click();
  await page.getByRole("button", { name: "5. Figures" }).click();
  await expect(page.getByText("Same picture 1 more time, also in other files")).toBeVisible();
  await expect(page.getByText("Seal of the City of Riverside")).toBeVisible();
  await expect(
    page.getByRole("img", { name: /Described copy in Notice of hearing.pdf, page 1/ }),
  ).toBeVisible();
  expect(await axe(page)).toEqual([]);
  await page.getByRole("button", { name: "Use this description" }).click();
  await expect.poll(() => posts.length).toBe(1);
  expect(posts[0]).toEqual({
    url: `/v1/review/jobs/${OTHER}/same-pictures`,
    body: { id: "p1-f3", targets: [{ job_id: JOB, id: "p1-f1" }] },
  });
  await expect(page.getByText("Description used for 1 copy.")).toBeVisible();
});

test("a described picture's words go to the copies the reviewer keeps ticked", async ({ page }) => {
  const posts: { url: string; body: unknown }[] = [];
  const same = [
    {
      id: "p1-f1",
      described: true,
      matches: [
        match(JOB, "p2-f1", 1),
        match(OTHER, "p1-f3", 0),
        match(OTHER, "p2-f2", 1, { described: true }),
      ],
    },
  ];
  await engine(
    page,
    [],
    { alt: "Seal of the City of Riverside", alt_source: "reviewer", confirmed: true },
    { same_pictures: same },
    posts,
  );
  await page.goto("/review");
  await page.getByLabel("Reviewer token").fill("secret-token");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  await page.getByRole("button", { name: /Review file 0f1e2d3c/ }).click();
  await page.getByRole("button", { name: "5. Figures" }).click();
  const group = page.getByRole("group", { name: /Same picture 3 more times/ });
  await expect(group.getByRole("checkbox")).toHaveCount(2); // the described copy is left alone
  expect(await axe(page)).toEqual([]);
  await group.getByRole("checkbox", { name: /this file, page 2/ }).uncheck();
  await group.getByRole("button", { name: "Use this description for 1 copy" }).click();
  await expect.poll(() => posts.length).toBe(1);
  expect(posts[0]).toEqual({
    url: `/v1/review/jobs/${JOB}/same-pictures`,
    body: { id: "p1-f1", targets: [{ job_id: OTHER, id: "p1-f3" }] },
  });
});

test("a heading joined to the paragraph below it can be split off, and joined again", async ({ page }) => {
  const puts: unknown[] = [];
  const splits: unknown[] = [];
  const joined = payload();
  const [plan] = joined.plan.pages;
  if (!plan) throw new Error("the sample has no page");
  const whole = block("p1-b2", "paragraph", "Working Groups Updates may include reports.", 640, {
    bbox: [72, 640, 400, 666],
    font_size: 11,
  });
  plan.blocks[1] = whole;
  await engine(page, puts, {}, { plan: joined.plan });
  await page.route(`${ENGINE}/v1/review/jobs/*/blocks/p1-b2/lines`, (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        lines: [
          { text: "Working Groups", can_split_after: true },
          { text: "Updates may include reports.", can_split_after: false },
        ],
      }),
    }),
  );
  await page.route(`${ENGINE}/v1/review/jobs/*/split`, async (route) => {
    splits.push(route.request().postDataJSON());
    const after = structuredClone(joined);
    const [p] = after.plan.pages;
    if (!p) throw new Error("the sample has no page");
    p.blocks.splice(
      1,
      1,
      block("p1-s1", "heading", "Working Groups", 654, { level: 2, split_from: "p1-b2" }),
      block("p1-b2", "paragraph", "Updates may include reports.", 640),
    );
    p.order.splice(1, 0, "p1-s1");
    await route.fulfill({ contentType: "application/json", body: JSON.stringify(after) });
  });
  await page.goto("/review");
  await page.getByLabel("Reviewer token").fill("secret-token");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  await page.getByRole("button", { name: /Review file 0f1e2d3c/ }).click();

  await page.getByRole("button", { name: /^Split “Working Groups/ }).click();
  await expect(page.getByRole("radio", { name: "Working Groups" })).toBeChecked();
  await expect(page.getByLabel("The first part is a")).toHaveValue("heading");
  expect(await axe(page)).toEqual([]);
  await page.getByRole("button", { name: "Split here" }).click();
  await expect(page.getByLabel("Role of “Working Groups”")).toHaveValue("heading");
  expect(splits).toEqual([{ block: "p1-b2", after: 1, role: "heading" }]);
  // the keyboard stays where the reviewer was working
  await expect(page.getByLabel("Role of “Updates may include reports.”")).toBeFocused();

  await page.getByRole("button", { name: "Undo the split of “Working Groups”" }).click();
  await expect.poll(() => puts).toEqual([{ join: ["p1-s1"] }]);
});

test("the boxes stay on the page picture when the list beside it is longer", async ({ page }) => {
  const data = payload();
  const [plan] = data.plan.pages;
  if (!plan) throw new Error("the sample has no page");
  for (let i = 0; i < 40; i++) {
    plan.blocks.push(block(`p1-x${i}`, "paragraph", `Line ${i}`, 600 - i * 10));
    plan.order.push(`p1-x${i}`);
  }
  await engine(page, [], {}, { plan: data.plan });
  await page.goto("/review");
  await page.getByLabel("Reviewer token").fill("secret-token");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  await page.getByRole("button", { name: /Review file 0f1e2d3c/ }).click();
  const picture = page.getByRole("img", { name: "Page 1 of the fixed file" });
  await expect(picture).toBeVisible();
  // the boxes are placed in percentages of the frame, so the frame has to end where the picture ends
  const gap = await picture.evaluate(
    (img) => (img.parentElement as HTMLElement).clientHeight - img.getBoundingClientRect().height,
  );
  expect(Math.abs(gap)).toBeLessThan(2);
});

test("a wrong token is explained", async ({ page }) => {
  await engine(page, []);
  await page.goto("/review");
  await page.getByLabel("Reviewer token").fill("wrong");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText("Reviewer token missing or wrong");
});

test("headings added inside the author's tags can be kept or turned back", async ({ page }) => {
  const puts: unknown[] = [];
  const heading = (id: string, text: string, confirmed: boolean, extra = {}) => ({
    id,
    kind: "new_heading",
    page: 1,
    text,
    alt: "",
    alt_source: "",
    confirmed,
    undone: false,
    ...extra,
  });
  const repaired = (undone: boolean) => ({
    ...payload([
      "page 2: r2: a paragraph that looks like a heading is now one; check it is (H4, underlined: Background)",
    ]),
    plan: null,
    repair: {
      route: "repair",
      reason: "the tags hold 94% of the text",
      coverage: 0.94,
      changes: { "headings added from the author's paragraphs": 2 },
      kept: {},
      items: [
        heading("r1", "H2, bold and in capitals: 1. CALL TO ORDER", true),
        heading("r2", "H4, underlined: Background", undone, { undone }),
      ],
      reviewed_alts: {},
      kept_as_text: undone ? ["r2"] : [],
    },
  });
  await page.route(`${ENGINE}/**`, async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    const json = (body: unknown) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname === "/v1/review/queue")
      return json([
        { id: payload().job.id, pages: 1, created_at: "2026-12-20T10:00:00Z", tagged: true, open_items: 1 },
      ]);
    if (url.pathname === "/v1/review/attention") return json([]);
    if (req.method() === "PUT") {
      puts.push(req.postDataJSON());
      return json(repaired(true));
    }
    return json(repaired(false));
  });
  await page.goto("/review");
  await page.getByLabel("Reviewer token").fill("secret-token");
  await page.getByRole("button", { name: "Show waiting files" }).click();
  await page.getByRole("button", { name: /Review file 0f1e2d3c/ }).click();
  await expect(page.getByText("Headings added from the author's paragraphs", { exact: true })).toBeVisible();
  await expect(page.getByText("1 to check: keep each one that is a heading.")).toBeVisible();
  expect(await axe(page)).toEqual([]);
  await page.getByRole("button", { name: "Not a heading: “Background”" }).click();
  await expect.poll(() => puts.length).toBe(1);
  expect(puts[0]).toEqual({ headings: { r2: false } });
  await expect(page.getByRole("button", { name: "Make it a heading: “Background”" })).toBeVisible();
});
