import { describe, expect, it } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { alertEventFixtures } from "./fixtures/alertEventFixtures";

const contractsPath = path.resolve(
  process.cwd(),
  "../../../contracts/events/examples",
);

// Event types with no contract example yet; the fixture follows the producer code.
const NO_EXAMPLE_YET = new Set(["inventory.stock.low"]);

const examples = new Map<string, { payload: Record<string, unknown> }>(
  readdirSync(contractsPath)
    .filter((file) => file.endsWith(".json"))
    .map((file) => {
      const example = JSON.parse(
        readFileSync(path.join(contractsPath, file), "utf-8"),
      );
      return [example.event_type, example];
    }),
);

describe("Alert event fixtures match their contract examples", () => {
  for (const fixture of Object.values(alertEventFixtures)) {
    if (NO_EXAMPLE_YET.has(fixture.event_type)) continue;

    it(fixture.event_type, () => {
      const example = examples.get(fixture.event_type);

      expect(
        example,
        `No contract example for ${fixture.event_type}`,
      ).toBeDefined();
      expect(Object.keys(fixture.payload).sort()).toEqual(
        Object.keys(example!.payload).sort(),
      );
    });
  }
});
