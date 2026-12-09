import { readdir, readFile } from "node:fs/promises";
import path from "node:path";

const distDir = path.resolve("dist");

const forbiddenStrings = [
  "__pushAlert",
  "__dropWebSocket",
  "ws://localhost:8080",
];

async function getFiles(directory) {
  const entries = await readdir(directory, { withFileTypes: true });

  const nestedFiles = await Promise.all(
    entries.map((entry) => {
      const fullPath = path.join(directory, entry.name);

      return entry.isDirectory()
        ? getFiles(fullPath)
        : [fullPath];
    }),
  );

  return nestedFiles.flat();
}

try {
  const files = await getFiles(distDir);
  const violations = [];

  for (const file of files) {
    const content = await readFile(file, "utf8");

    for (const forbidden of forbiddenStrings) {
      if (content.includes(forbidden)) {
        violations.push(`${file}: found "${forbidden}"`);
      }
    }
  }

  if (violations.length > 0) {
    console.error("Production build contains mock-only code:");
    console.error(violations.join("\n"));
    process.exit(1);
  }

  console.log("Production build check passed: no mock hooks found.");
} catch (error) {
  console.error("Production build check failed:", error.message);
  process.exit(1);
}
