import type { ValidatedAnomalyIncidentEvent } from "../api/websocketSchemas";

export type IncidentEvent = ValidatedAnomalyIncidentEvent;
export type IncidentPayload = IncidentEvent["payload"];

export type IncidentType = IncidentPayload["type"];
export type IncidentState = IncidentPayload["state"];
export type IncidentSeverity = IncidentPayload["severity"];

export type Incident = IncidentPayload & {
  event_id: string;
  occurred_at: string;
}
