import type { AlertMessage } from "../types/forecast";
import { MAX_ALERTS } from "../config/alerts";

/** Add an alert. ETA updates keep one card per shipment; the newest predictedAt wins. */
export function mergeAlert(
  prev: AlertMessage[],
  data: AlertMessage,
): AlertMessage[] {
  if (
    data.type !== "shipment-eta-update" ||
    !data.shipmentId ||
    !data.predictedAt
  ) {
    return [data, ...prev].slice(0, MAX_ALERTS);
  }

  const incoming = Date.parse(data.predictedAt);
  if (!Number.isFinite(incoming)) return prev;

  const existing = prev.find(
    (a) => a.type === "shipment-eta-update" && a.shipmentId === data.shipmentId,
  );

  const existingTime = existing?.predictedAt
    ? Date.parse(existing.predictedAt)
    : NaN;

  if (Number.isFinite(existingTime) && incoming <= existingTime) {
    return prev;
  }

  return [
    data,
    ...prev.filter(
      (a) =>
        !(a.type === "shipment-eta-update" && a.shipmentId === data.shipmentId),
    ),
  ].slice(0, MAX_ALERTS);
}

/**
 * Merge a WebSocket batch in one pass.
 * Preserves newest-first ordering, ETA deduplication and the memory cap.
 */
export function mergeAlerts(
  prev: AlertMessage[],
  batch: AlertMessage[],
): AlertMessage[] {
  if (batch.length === 0) return prev;

  const hasEtaUpdates = batch.some(
    (alert) =>
      alert.type === "shipment-eta-update" &&
      alert.shipmentId &&
      alert.predictedAt,
  );

  if (!hasEtaUpdates) {
    const result: AlertMessage[] = [];

    for (
      let index = batch.length - 1;
      index >= 0 && result.length < MAX_ALERTS;
      index--
    ) {
      result.push(batch[index]);
    }

    for (
      let index = 0;
      index < prev.length && result.length < MAX_ALERTS;
      index++
    ) {
      result.push(prev[index]);
    }

    return result;
  }

  const previousEtaTimes = new Map<string, number>();

  for (const alert of prev) {
    if (
      alert.type === "shipment-eta-update" &&
      alert.shipmentId &&
      !previousEtaTimes.has(alert.shipmentId)
    ) {
      previousEtaTimes.set(
        alert.shipmentId,
        alert.predictedAt ? Date.parse(alert.predictedAt) : NaN,
      );
    }
  }

  const accepted: { alert: AlertMessage; index: number }[] = [];
  const latestBatchEta = new Map<
    string,
    { alert: AlertMessage; index: number; timestamp: number }
  >();

  batch.forEach((alert, index) => {
    if (
      alert.type !== "shipment-eta-update" ||
      !alert.shipmentId ||
      !alert.predictedAt
    ) {
      accepted.push({ alert, index });
      return;
    }

    const timestamp = Date.parse(alert.predictedAt);
    if (!Number.isFinite(timestamp)) return;

    const previousTimestamp = previousEtaTimes.get(alert.shipmentId);
    const batchWinner = latestBatchEta.get(alert.shipmentId);
    const newestTimestamp = batchWinner?.timestamp ?? previousTimestamp;

    if (
      newestTimestamp !== undefined &&
      Number.isFinite(newestTimestamp) &&
      timestamp <= newestTimestamp
    ) {
      return;
    }

    latestBatchEta.set(alert.shipmentId, {
      alert,
      index,
      timestamp,
    });
  });

  for (const winner of latestBatchEta.values()) {
    accepted.push({
      alert: winner.alert,
      index: winner.index,
    });
  }

  accepted.sort((a, b) => b.index - a.index);

  const replacedShipments = new Set(latestBatchEta.keys());

  const retainedPrevious = prev.filter(
    (alert) =>
      !(
        alert.type === "shipment-eta-update" &&
        alert.shipmentId &&
        replacedShipments.has(alert.shipmentId)
      ),
  );

  return [...accepted.map((item) => item.alert), ...retainedPrevious].slice(
    0,
    MAX_ALERTS,
  );
}
