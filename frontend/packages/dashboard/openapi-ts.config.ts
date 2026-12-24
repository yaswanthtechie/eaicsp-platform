import { defineConfig } from "@hey-api/openapi-ts";

const contracts = "../../../contracts/openapi";

export default defineConfig({
  input: [
    `${contracts}/inventory.yaml`,
    `${contracts}/analytics-kpis.yaml`,
    `${contracts}/analytics-client-kpis.yaml`,
    `${contracts}/supplier-risk.yaml`,
    `${contracts}/anomaly-detection.yaml`,
    `${contracts}/auth.yaml`,
  ],
  output: [
    { path: "src/api/generated/inventory" },
    { path: "src/api/generated/analytics-kpis" },
    { path: "src/api/generated/analytics-client-kpis" },
    { path: "src/api/generated/supplier-risk" },
    { path: "src/api/generated/anomaly-detection" },
    { path: "src/api/generated/auth" },
  ],
  plugins: ["@hey-api/typescript", "zod"],
});
