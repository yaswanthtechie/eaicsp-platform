import { describe, expect, it } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { alertEventFixtures } from "./fixtures/alertEventFixtures";

const contractsPath = path.resolve(
  process.cwd(),
  "../../../contracts/events/examples",
);

const contractFiles = readdirSync(contractsPath).filter((file) =>
  file.endsWith(".json"),
);

describe("Alert event contract fixtures", () => {
  it("checks all contract examples against fixtures", () => {
    expect(contractFiles).toHaveLength(11);

    for (const file of contractFiles) {
      const contract = JSON.parse(
        readFileSync(path.join(contractsPath, file), "utf-8"),
      );

      const fixture = Object.values(alertEventFixtures).find(
        (event) => event.event_type === contract.event_type,
      );

      expect(fixture, `Fixture missing for ${contract.event_type}`).toBeDefined();

      expect(Object.keys(fixture!.payload).sort()).toEqual(
        Object.keys(contract.payload).sort(),
      );
    }
  });
});
