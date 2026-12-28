import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, beforeEach } from "vitest";
import Incidents from "../pages/Incidents";
import type { Incident } from "../types/incident";

const createIncident = (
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

function renderIncidents(incidents: Incident[]) {
  return render(
    <MemoryRouter>
      <Incidents
        incidents={incidents}
        productNames={{}}
        warehouseNames={{}}
      />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  window.history.replaceState({}, "", "/");
});

describe("Incidents page", () => {
  it("displays a new incident", () => {
    renderIncidents([createIncident()]);

    const row = screen.getByRole("row", {
      name: /INC-a1b2c3d4e5f6/,
    });

    expect(within(row).getByText("INC-a1b2c3d4e5f6")).toBeTruthy();
    expect(within(row).getByText("SKU-000123")).toBeTruthy();
    expect(within(row).getByText("Open")).toBeTruthy();
    expect(within(row).getByText("High")).toBeTruthy();
  });

  it("shows an updated incident in the same row", () => {
    const incident = createIncident({
      state: "updated",
      anomaly_count: 6,
      event_id: "event-002",
      occurred_at: "2026-12-09T09:00:00.000Z",
    });

    renderIncidents([incident]);

    const row = screen.getByRole("row", {
      name: /INC-a1b2c3d4e5f6/,
    });

    expect(within(row).getByText("Updated")).toBeTruthy();
    expect(within(row).getByText("6")).toBeTruthy();
    expect(screen.getAllByText("INC-a1b2c3d4e5f6")).toHaveLength(1);
  });

  it("shows resolved incidents below active incidents", () => {
    const incidents = [
      createIncident({
        incident_id: "INC-a1b2c3d4e5f6",
        state: "resolved",
        last_seen: "2026-12-09",
      }),
      createIncident({
        incident_id: "INC-b2c3d4e5f6a1",
        state: "open",
        last_seen: "2026-12-08",
      }),
    ];

    renderIncidents(incidents);

    const rows = screen.getAllByRole("row");

    const activeRow = rows.find((row) =>
      within(row).queryByText("INC-b2c3d4e5f6a1"),
    );

    const resolvedRow = rows.find((row) =>
      within(row).queryByText("INC-a1b2c3d4e5f6"),
    );

    expect(activeRow).toBeTruthy();
    expect(resolvedRow).toBeTruthy();

    expect(rows.indexOf(activeRow!)).toBeLessThan(
      rows.indexOf(resolvedRow!),
    );
  });

  it("filters incidents by state", () => {
    const incidents = [
      createIncident({
        incident_id: "INC-a1b2c3d4e5f6",
        state: "open",
      }),
      createIncident({
        incident_id: "INC-b2c3d4e5f6a1",
        state: "resolved",
      }),
    ];

    renderIncidents(incidents);

    fireEvent.change(screen.getByLabelText(/state/i), {
      target: { value: "open" },
    });

    expect(screen.getByText("INC-a1b2c3d4e5f6")).toBeTruthy();
    expect(screen.queryByText("INC-b2c3d4e5f6a1")).toBeNull();
  });

  it("filters incidents by severity", () => {
    const incidents = [
      createIncident({
        incident_id: "INC-a1b2c3d4e5f6",
        severity: "high",
      }),
      createIncident({
        incident_id: "INC-b2c3d4e5f6a1",
        severity: "low",
      }),
    ];

    renderIncidents(incidents);

    fireEvent.change(screen.getByLabelText(/severity/i), {
      target: { value: "high" },
    });

    expect(screen.getByText("INC-a1b2c3d4e5f6")).toBeTruthy();
    expect(screen.queryByText("INC-b2c3d4e5f6a1")).toBeNull();
  });

  it("displays an unknown state without crashing", () => {
    const incident = createIncident({
      state: "acknowledged" as Incident["state"],
    });

    renderIncidents([incident]);

    const row = screen.getByRole("row", {
      name: /INC-a1b2c3d4e5f6/,
    });

    expect(within(row).getByText("Unknown (acknowledged)")).toBeTruthy();
  });

  it("opens the incident detail drawer when an incident is clicked", () => {
    renderIncidents([createIncident()]);

    fireEvent.click(
      screen.getByRole("button", {
        name: "View incident INC-a1b2c3d4e5f6",
      }),
    );

    const dialog = screen.getByRole("dialog");

    expect(
      within(dialog).getByRole("heading", {
        name: "Incident Details",
      }),
    ).toBeTruthy();

    expect(within(dialog).getByText("SKU-000123")).toBeTruthy();
  });

  it("shows the live-only history message", () => {
    renderIncidents([createIncident()]);

    expect(
      screen.getByText("Live only: history not available yet"),
    ).toBeTruthy();
  });

  it("formats anomaly count and date-only fields correctly in the table", () => {
    renderIncidents([createIncident()]);

    const row = screen.getByRole("row", {
      name: /INC-a1b2c3d4e5f6/,
    });

    expect(within(row).getByText("5")).toBeTruthy();
    expect(within(row).getByText("5 Dec 2026")).toBeTruthy();
    expect(within(row).getByText("9 Dec 2026")).toBeTruthy();
    expect(within(row).queryByText(/5:30 am/i)).toBeNull();
  });

  it("formats incident details without adding times to date-only fields", () => {
    renderIncidents([createIncident()]);

    fireEvent.click(
      screen.getByRole("button", {
        name: "View incident INC-a1b2c3d4e5f6",
      }),
    );

    const dialog = screen.getByRole("dialog");

    expect(within(dialog).getByText("5 Dec 2026")).toBeTruthy();
    expect(within(dialog).getByText("9 Dec 2026")).toBeTruthy();
    expect(within(dialog).getByText("5")).toBeTruthy();
    expect(within(dialog).queryByText(/5:30 am/i)).toBeNull();
  });
});
