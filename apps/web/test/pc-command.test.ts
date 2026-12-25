import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "vitest";

const ROOT = join(__dirname, "../../..");

// Typed as "deploy\pc", Windows PowerShell picks pc.ps1 over pc.cmd and refuses to run it: scripts are off by
// default. pc.cmd starts it with the right setting, so every instruction has to name the .cmd file.
test.each(["docs/run-on-your-pc.md", "deploy/pc.ps1"])("%s gives commands that run on a new PC", (file) => {
  const text = readFileSync(join(ROOT, file), "utf8");
  expect(text).toContain("deploy\\pc.cmd start");
  expect(text.match(/deploy\\pc(?!\.cmd)[^\n]*/g) ?? []).toEqual([]);
});
