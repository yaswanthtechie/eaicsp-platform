import type { AnalyticsEventEnvelope } from "./forecast";

export type IncidentType = "spike" | "drop";

export type IncidentState = "open" | "updated" | "resolved";

export type IncidentSeverity = "high" | "medium" | "low";

export interface IncidentPayload {
  incident_id: string;
  sku_id: string;
  warehouse_id: string;
  type: IncidentType;
  state: string;
  severity: IncidentSeverity;
  first_seen: string;
  last_seen: string;
  anomaly_count: number;
}

export type IncidentEvent = Omit<
  AnalyticsEventEnvelope,
  "event_type" | "event_version" | "producer" | "payload"
> & {
  event_type: "anomaly.incident";
  event_version: 1;
  producer: "anomaly-detection-service";
  payload: IncidentPayload;
};

export interface Incident extends IncidentPayload {
  event_id: string;
  occurred_at: string;
}
