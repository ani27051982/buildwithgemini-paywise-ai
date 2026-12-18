import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["tests/web/**/*.test.js"],
    coverage: {
      provider: "v8",
      include: ["frontend/static/**/*.js"],
      reporter: ["text", "lcov"],
      reportsDirectory: "coverage-web",
    },
  },
});
