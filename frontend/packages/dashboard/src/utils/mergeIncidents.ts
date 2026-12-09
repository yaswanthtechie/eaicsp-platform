import type { Incident, IncidentEvent } from "../types/incident";

export function mergeIncidents(
  existing: Incident[],
  incomingEvents: IncidentEvent[],
): Incident[] {
  const incidentsById = new Map<string, Incident>(
    existing.map((incident) => [incident.incident_id, incident]),
  );

  for (const event of incomingEvents) {
    const incoming: Incident = {
      ...event.payload,
      event_id: event.event_id,
      occurred_at: event.occurred_at,
    };

    const current = incidentsById.get(incoming.incident_id);

    if (!current) {
      incidentsById.set(incoming.incident_id, incoming);
      continue;
    }

    const incomingTime = Date.parse(incoming.occurred_at);
    const currentTime = Date.parse(current.occurred_at);

    if (
      Number.isFinite(incomingTime) &&
      Number.isFinite(currentTime) &&
      incomingTime < currentTime
    ) {
      continue;
    }

    incidentsById.set(incoming.incident_id, incoming);
  }

  return Array.from(incidentsById.values()).sort((a, b) => {
    const lastSeenComparison = b.last_seen.localeCompare(a.last_seen);

    if (lastSeenComparison !== 0) {
      return lastSeenComparison;
    }

    return b.occurred_at.localeCompare(a.occurred_at);
  });
}
