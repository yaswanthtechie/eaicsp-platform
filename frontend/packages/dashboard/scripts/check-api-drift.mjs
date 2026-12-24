import { execFileSync } from "node:child_process";
import {
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const contractsDir = path.resolve(root, "../../../contracts/openapi");
const generatedDir = path.join(root, "src/api/generated");
const tempDir = mkdtempSync(path.join(root, ".api-drift-"));
const configPath = path.join(tempDir, "openapi-ts.config.mjs");
const tempOutputDir = path.join(tempDir, "generated");

const contractNames = [
  "inventory",
  "analytics-kpis",
  "analytics-client-kpis",
  "supplier-risk",
  "anomaly-detection",
  "auth",
];

function listFiles(directory, prefix = "") {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const relativePath = path.join(prefix, entry.name);
    const absolutePath = path.join(directory, entry.name);

    if (entry.isDirectory()) {
      return listFiles(absolutePath, relativePath);
    }

    return [relativePath];
  });
}

try {
  const inputs = contractNames.map((name) =>
    path.join(contractsDir, `${name}.yaml`),
  );

  const outputs = contractNames.map((name) => ({
    path: path.join(tempOutputDir, name),
  }));

  const config = `
import { defineConfig } from "@hey-api/openapi-ts";

export default defineConfig({
  input: ${JSON.stringify(inputs)},
  output: ${JSON.stringify(outputs)},
  plugins: ["@hey-api/typescript", "zod"],
});
`;

  writeFileSync(configPath, config, "utf8");

  const cliPath = path.join(
    root,
    "node_modules/@hey-api/openapi-ts/bin/run.js",
  );

  console.log("Generating temporary API files from OpenAPI contracts...");

  execFileSync(
    process.execPath,
    [cliPath, "--file", configPath, "--no-log-file"],
    {
      cwd: root,
      stdio: "inherit",
    },
  );

  const differences = [];

  for (const name of contractNames) {
    const expectedDir = path.join(generatedDir, name);
    const actualDir = path.join(tempOutputDir, name);

    const expectedFiles = listFiles(expectedDir).sort();
    const actualFiles = listFiles(actualDir).sort();

    const allFiles = new Set([...expectedFiles, ...actualFiles]);

    for (const file of allFiles) {
      const expectedPath = path.join(expectedDir, file);
      const actualPath = path.join(actualDir, file);

      if (!expectedFiles.includes(file)) {
        differences.push(`${name}/${file} is missing from committed output`);
        continue;
      }

      if (!actualFiles.includes(file)) {
        differences.push(`${name}/${file} is missing from generated output`);
        continue;
      }

      const expected = readFileSync(expectedPath);
      const actual = readFileSync(actualPath);

      if (!expected.equals(actual)) {
        differences.push(`${name}/${file} differs from generated output`);
      }
    }
  }

  if (differences.length > 0) {
    console.error("\nAPI generated files are out of date:");
    for (const difference of differences) {
      console.error(`- ${difference}`);
    }
    console.error("\nRun npm run gen:api and commit the generated changes.");
    process.exitCode = 1;
  } else {
    console.log("\nAPI drift check passed. Generated files match all six contracts.");
  }
} catch (error) {
  console.error("API drift check could not complete.");
  console.error(error instanceof Error ? error.message : String(error));
  process.exitCode = 1;
} finally {
  rmSync(tempDir, { recursive: true, force: true });
}
