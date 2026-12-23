import { afterEach, describe, expect, it } from "vitest";

import i18n from "../i18n";
import {
  formatNumber,
  formatCurrency,
  formatPercentage,
  formatDateTime,
} from "../utils/formatting";

afterEach(async () => {
  await i18n.changeLanguage("en");
});

describe("Localization", () => {
  it("changes text when the language changes", async () => {
    await i18n.changeLanguage("en");

    expect(i18n.t("app.title")).toBe("Executive Dashboard");

    await i18n.changeLanguage("hi");

    expect(i18n.t("app.title")).toBe("कार्यकारी डैशबोर्ड");
  });

  it("formats numbers using Indian grouping", async () => {
    await i18n.changeLanguage("en");

    expect(formatNumber(1234567)).toBe("12,34,567");
  });

  it("formats currency in INR", async () => {
    await i18n.changeLanguage("en");

    expect(formatCurrency(1234)).toContain("₹");
  });

  it("formats percentages", async () => {
    await i18n.changeLanguage("en");

    expect(formatPercentage(25)).toContain("%");
  });

  it("converts UTC time to Indian Standard Time", async () => {
    await i18n.changeLanguage("en");

    const result = formatDateTime("2025-01-01T00:00:00.000Z");

    expect(result).toContain("5:30");
  });
});
