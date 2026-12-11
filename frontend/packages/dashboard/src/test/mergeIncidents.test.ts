import { describe, expect, it } from "vitest";
import { mergeIncidents } from "../utils/mergeIncidents";
import type { Incident, IncidentEvent } from "../types/incident";

const createIncidentEvent = (
  overrides: Partial<IncidentEvent["payload"]> = {},
  eventOverrides: Partial<IncidentEvent> = {},
): IncidentEvent => ({
  event_id: "event-001",
  event_type: "anomaly.incident",
  event_version: 1,
  producer: "anomaly-detection-service",
  occurred_at: "2026-12-09T08:00:00.000Z",
  payload: {
    incident_id: "INC-a1b2c3d4e5f6",
    sku_id: "SKU-000123",
    warehouse_id: "WH-BLR-01",
    type: "spike",
    state: "open",
    severity: "high",
    first_seen: "2026-12-05",
    last_seen: "2026-12-09",
    anomaly_count: 5,
    ...overrides,
  },
  ...eventOverrides,
});

const createExistingIncident = (
  overrides: Partial<Incident> = {},
): Incident => ({
  event_id: "event-001",
  occurred_at: "2026-12-09T08:00:00.000Z",
  incident_id: "INC-a1b2c3d4e5f6",
  sku_id: "SKU-000123",
  warehouse_id: "WH-BLR-01",
  type: "spike",
  state: "open",
  severity: "high",
  first_seen: "2026-12-05",
  last_seen: "2026-12-09",
  anomaly_count: 5,
  ...overrides,
});

describe("mergeIncidents", () => {
  it("adds a new incident", () => {
    const result = mergeIncidents([], [createIncidentEvent()]);

    expect(result).toHaveLength(1);
    expect(result[0].incident_id).toBe("INC-a1b2c3d4e5f6");
  });

  it("updates the existing incident without creating another row", () => {
    const existing = [createExistingIncident()];

    const updatedEvent = createIncidentEvent(
      {
        state: "updated",
        anomaly_count: 6,
        last_seen: "2026-12-10",
      },
      {
        event_id: "event-002",
        occurred_at: "2026-12-10T08:00:00.000Z",
      },
    );

    const result = mergeIncidents(existing, [updatedEvent]);

    expect(result).toHaveLength(1);
    expect(result[0].state).toBe("updated");
    expect(result[0].anomaly_count).toBe(6);
    expect(result[0].event_id).toBe("event-002");
  });

  it("keeps only one entry for the same incident ID", () => {
    const firstEvent = createIncidentEvent();

    const secondEvent = createIncidentEvent(
      { anomaly_count: 6 },
      {
        event_id: "event-002",
        occurred_at: "2026-12-09T09:00:00.000Z",
      },
    );

    const result = mergeIncidents([], [firstEvent, secondEvent]);

    expect(result).toHaveLength(1);
    expect(result[0].anomaly_count).toBe(6);
  });

  it("does not replace a newer snapshot with an older event", () => {
    const existing = [
      createExistingIncident({
        event_id: "event-002",
        occurred_at: "2026-12-09T10:00:00.000Z",
        anomaly_count: 7,
      }),
    ];

    const olderEvent = createIncidentEvent(
      { anomaly_count: 4 },
      {
        event_id: "event-001",
        occurred_at: "2026-12-09T08:00:00.000Z",
      },
    );

    const result = mergeIncidents(existing, [olderEvent]);

    expect(result).toHaveLength(1);
    expect(result[0].anomaly_count).toBe(7);
    expect(result[0].event_id).toBe("event-002");
  });

  it("keeps resolved incidents in the result", () => {
    const resolvedEvent = createIncidentEvent(
      { state: "resolved" },
      {
        event_id: "event-003",
        occurred_at: "2026-12-09T11:00:00.000Z",
      },
    );

    const result = mergeIncidents([], [resolvedEvent]);

    expect(result).toHaveLength(1);
    expect(result[0].state).toBe("resolved");
  });

  it("preserves insertion order without sorting incidents", () => {
    const firstEvent = createIncidentEvent({
      last_seen: "2026-12-07",
    });

    const secondEvent = createIncidentEvent(
      {
        incident_id: "INC-b2c3d4e5f6a1",
        last_seen: "2026-12-09",
      },
      {
        event_id: "event-002",
        occurred_at: "2026-12-09T09:00:00.000Z",
      },
    );

    const result = mergeIncidents([], [firstEvent, secondEvent]);

    expect(result).toHaveLength(2);
    expect(result[0].incident_id).toBe("INC-a1b2c3d4e5f6");
    expect(result[1].incident_id).toBe("INC-b2c3d4e5f6a1");

  });
});
