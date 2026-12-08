import { describe, expect, it } from "vitest";
import { mergeAlert, mergeAlerts } from "../utils/mergeAlert";
import { MAX_ALERTS } from "../config/alerts";
import type { AlertMessage } from "../types/forecast";

const eta = (id: string, predictedAt: string): AlertMessage => ({
  id, type: "shipment-eta-update", severity: "info", message: id,
  timestamp: predictedAt, shipmentId: "SHP-2026-000077", predictedAt,
});

const alert = (id: string): AlertMessage => ({
  id, type: "low-stock", severity: "warning", message: id,
  timestamp: "2026-10-15T07:00:00Z",
});

describe("mergeAlert", () => {
  it("replaces the card when a newer prediction arrives", () => {
    const out = mergeAlert([eta("a", "2026-10-15T06:00:00Z")], eta("b", "2026-10-15T07:00:00Z"));
    expect(out.map((a) => a.id)).toEqual(["b"]);
  });

  it("ignores an older prediction for the same shipment", () => {
    const prev = [eta("b", "2026-10-15T07:00:00Z")];
    expect(mergeAlert(prev, eta("a", "2026-10-15T06:00:00Z"))).toBe(prev);
  });

  it("does not exceed the configured alert memory limit", () => {
    const previous = Array.from(
      { length: MAX_ALERTS },
      (_, index) => alert(`alert-${index}`),
    );

    const result = mergeAlert(previous, alert("newest-alert"));

    expect(result).toHaveLength(MAX_ALERTS);
  });

  it("keeps the newest alert and drops the oldest alert when the limit is reached", () => {
    const previous = Array.from(
      { length: MAX_ALERTS },
      (_, index) => alert(`alert-${index}`),
    );

    const result = mergeAlert(previous, alert("newest-alert"));

    expect(result[0].id).toBe("newest-alert");
    expect(result.some((item) => item.id === "alert-0")).toBe(true);
    expect(result.some((item) => item.id === `alert-${MAX_ALERTS - 1}`)).toBe(false);
    expect(result[result.length - 1].id).toBe(`alert-${MAX_ALERTS - 2}`);
    expect(result[result.length - 1].id).toBe("alert-9998");
  });

  it("applies the memory limit after replacing an ETA update", () => {
    const previous = Array.from(
      { length: MAX_ALERTS },
      (_, index) => alert(`alert-${MAX_ALERTS - index - 1}`),
    );

    previous[MAX_ALERTS - 1] = eta(
      "old-eta",
      "2026-10-15T06:00:00Z",
    );

    const result = mergeAlert(
      previous,
      eta("new-eta", "2026-10-15T07:00:00Z"),
    );

    expect(result).toHaveLength(MAX_ALERTS);
    expect(result[0].id).toBe("new-eta");
    expect(result.some((item) => item.id === "old-eta")).toBe(false);
  });

  it("merges a batch of ordinary alerts in newest-first order", () => {
    const previous = [alert("old")];
    const batch = [
      alert("first"),
      alert("second"),
      alert("third"),
    ];

    const result = mergeAlerts(previous, batch);

    expect(result.map((item) => item.id)).toEqual([
      "third",
      "second",
      "first",
      "old",
    ]);
  });

  it("does not exceed the configured limit and drops the oldest alerts when merging a batch", () => {
    const previous = Array.from(
      { length: MAX_ALERTS },
      (_, index) => alert(`old-${index}`),
    );

    const batch = [
      alert("batch-first"),
      alert("batch-second"),
      alert("batch-third"),
    ];

    const result = mergeAlerts(previous, batch);

    expect(result).toHaveLength(MAX_ALERTS);

    expect(result.slice(0, 3).map((item) => item.id)).toEqual([
      "batch-third",
      "batch-second",
      "batch-first",
    ]);

    expect(result.some((item) => item.id === "old-0")).toBe(true);
    expect(result.some((item) => item.id === `old-${MAX_ALERTS - 1}`)).toBe(false);
  });

  it("keeps only the newest ETA update for a shipment in a batch", () => {
    const older = eta("eta-old", "2026-10-15T06:00:00Z");
    const newer = eta("eta-new", "2026-10-15T07:00:00Z");

    const result = mergeAlerts([], [newer, older]);

    expect(result.map((item) => item.id)).toEqual(["eta-new"]);
  });

  it("preserves the existing ETA update when a batch contains an older prediction", () => {
    const previous = [
      eta("eta-current", "2026-10-15T07:00:00Z"),
    ];

    const result = mergeAlerts(previous, [
      eta("eta-older", "2026-10-15T06:00:00Z"),
    ]);

    expect(result.map((item) => item.id)).toEqual(["eta-current"]);
  });
});
