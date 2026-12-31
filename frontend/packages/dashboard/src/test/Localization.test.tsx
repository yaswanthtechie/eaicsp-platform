import { afterEach, describe, expect, it, vi } from "vitest";

import i18n from "../i18n";
import {
  formatNumber,
  formatCurrency,
  formatPercentage,
  formatDateTime,
} from "../utils/formatting";

afterEach(async () => {
  await i18n.changeLanguage("en");
  vi.restoreAllMocks();
});

describe("Localization", () => {
  it("changes text when the language changes", async () => {
    await i18n.changeLanguage("en");

    expect(i18n.t("app.title")).toBe("Executive Dashboard");

    await i18n.changeLanguage("hi");

    expect(i18n.t("app.title")).toBe("कार्यकारी डैशबोर्ड");
  });

  it("falls back to English when a translation is missing in Hindi", async () => {
    i18n.addResource(
      "en",
      "translation",
      "reviewFallback.onlyEnglish",
      "English fallback text",
    );

    await i18n.changeLanguage("hi");

    expect(i18n.t("reviewFallback.onlyEnglish")).toBe(
      "English fallback text",
    );
  });

  it("logs a missing translation warning only once in development", async () => {
    if (!import.meta.env.DEV) {
      return;
    }

    const consoleWarn = vi
      .spyOn(console, "warn")
      .mockImplementation(() => {});

    await i18n.changeLanguage("hi");

    i18n.t("reviewMissing.warningOnce");
    i18n.t("reviewMissing.warningOnce");

    expect(consoleWarn).toHaveBeenCalledTimes(1);
    expect(consoleWarn).toHaveBeenCalledWith(
      "[i18n] Missing translation: translation:reviewMissing.warningOnce",
    );
  });

  it("formats numbers using Indian grouping", async () => {
    await i18n.changeLanguage("en");

    expect(formatNumber(1234567)).toBe("12,34,567");
  });

  it("formats currency in INR", async () => {
    await i18n.changeLanguage("en");

    expect(formatCurrency(1234)).toContain("₹1,234.00");
  });

  it("formats percentages", async () => {
    await i18n.changeLanguage("en");

    expect(formatPercentage(0.25)).toContain("25%");
  });

  it("converts UTC time to Indian Standard Time", async () => {
    await i18n.changeLanguage("en");

    const result = formatDateTime("2025-01-01T00:00:00.000Z");

    expect(result).toContain("5:30");
  });
});
