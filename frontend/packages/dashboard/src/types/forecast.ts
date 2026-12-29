import type {
  ValidatedAnalyticsEvent,
  ValidatedInventoryItem,
  ValidatedInventoryUpdate,
} from "../api/websocketSchemas";
export interface ForecastPoint {
  date: string; // "2026-08-01"
  predicted: number;
  lower_bound: number; // confidence band bottom
  upper_bound: number; // confidence band top
  actual?: number | null; // only for past dates
}

export type InventoryItem = ValidatedInventoryItem;

export type AlertType =
  | "low-stock"
  | "forecast-change"
  | "system"
  | "cold-chain-anomaly"
  | "supplier-risk-change"
  | "shipment-eta-update"
  | "forecast-batch-completed"
  | "data-pipeline-completed";

export type AlertSeverity = "critical" | "warning" | "info" | "success";
export interface AlertMessage {
  id: string;
  type: AlertType;
  severity: AlertSeverity;
  message: string;
  timestamp: string; // ISO 8601 timestamp
  title?: string;
  shipmentId?: string;
  predictedAt?: string;
  supplierId?: string;

  // C6: Original WebSocket event details
  eventType?: string;
  producer?: string;
  eventVersion?: string | number;
  traceId?: string | null;
  payload?: Record<string, unknown>;

}

export type InventoryUpdate = ValidatedInventoryUpdate;

export type AnalyticsEventEnvelope = ValidatedAnalyticsEvent;

export type WebSocketMessage = AlertMessage | InventoryUpdate;