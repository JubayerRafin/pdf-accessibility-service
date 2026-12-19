import { defineConfig } from "vitest/config";

export default defineConfig({
  test: { include: ["test/**/*.test.ts"], testTimeout: 30000, environment: "node" },
  resolve: { alias: { "@": new URL("./src", import.meta.url).pathname } },
});
