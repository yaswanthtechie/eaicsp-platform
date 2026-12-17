import { execFileSync } from "node:child_process";
import { describe, expect, it } from "vitest";

describe("Generated API drift", () => {
  it(
    "keeps generated API files synchronized with OpenAPI contracts",
    () => {
      const output = execFileSync(
        process.execPath,
        ["scripts/check-api-drift.mjs"],
        {
          cwd: process.cwd(),
          encoding: "utf8",
          stdio: "pipe",
        },
      );

      expect(output).toContain("API drift check passed");
    },
    60_000,
  );
});
