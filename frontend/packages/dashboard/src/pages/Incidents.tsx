import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { Link } from "react-router-dom";
import type { Incident } from "../types/incident";
import { formatProductLabel, formatWarehouseLabel } from "../api/inventory";
import { colors, radius, space } from "../tokens";

interface IncidentsProps {
  incidents: Incident[];
  productNames: Record<string, string>;
  warehouseNames: Record<string, string>;
}

type StateFilter = "all" | "open" | "updated" | "resolved";
type SeverityFilter = "all" | "high" | "medium" | "low";

function getStateLabel(state: string): string {
  switch (state) {
    case "open":
      return "Open";
    case "updated":
      return "Updated";
    case "resolved":
      return "Resolved";
    default:
      return state;
  }
}

function getSeverityLabel(severity: string): string {
  switch (severity) {
    case "high":
      return "High";
    case "medium":
      return "Medium";
    case "low":
      return "Low";
    default:
      return `Unknown (${severity})`;
  }
}

function getTypeLabel(type: string): string {
  switch (type) {
    case "spike":
      return "Spike";
    case "drop":
      return "Drop";
    default:
      return `Unknown (${type})`;
  }
}

function getStateColor(state: string): string {
  switch (state) {
    case "open":
      return colors.danger;
    case "updated":
      return colors.warning;
    case "resolved":
      return colors.success;
    default:
      return colors.textMuted;
  }
}

function getSeverityColor(severity: string): string {
  switch (severity) {
    case "high":
      return colors.danger;
    case "medium":
      return colors.warning;
    case "low":
      return colors.success;
    default:
      return colors.textMuted;
  }
}

export default function Incidents({
  incidents,
  productNames,
  warehouseNames,
}: IncidentsProps) {
  const [stateFilter, setStateFilter] = useState<StateFilter>("all");
  const [severityFilter, setSeverityFilter] = useState<SeverityFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedIncidentId, setSelectedIncidentId] = useState<string | null>(
    null,
  );

  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);

  const selectedIncident =
    incidents.find((incident) => incident.incident_id === selectedIncidentId) ??
    null;

  const totalIncidents = incidents.length;
  const openIncidents = incidents.filter(
    (incident) => incident.state === "open",
  ).length;
  const updatedIncidents = incidents.filter(
    (incident) => incident.state === "updated",
  ).length;
  const resolvedIncidents = incidents.filter(
    (incident) => incident.state === "resolved",
  ).length;

  useEffect(() => {
    if (!selectedIncidentId) return;

    previouslyFocusedRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    closeButtonRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setSelectedIncidentId(null);
        return;
      }

      if (event.key !== "Tab") return;

      const dialog = closeButtonRef.current?.closest('[role="dialog"]');
      if (!dialog) return;

      const focusableElements = Array.from(
        dialog.querySelectorAll<HTMLElement>(
          'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      );

      if (focusableElements.length === 0) {
        event.preventDefault();
        return;
      }

      const firstElement = focusableElements[0];
      const lastElement = focusableElements[focusableElements.length - 1];

      if (event.shiftKey && document.activeElement === firstElement) {
        event.preventDefault();
        lastElement.focus();
      } else if (!event.shiftKey && document.activeElement === lastElement) {
        event.preventDefault();
        firstElement.focus();
      }
    }

    document.addEventListener("keydown", handleKeyDown);

    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      previouslyFocusedRef.current?.focus();
    };
  }, [selectedIncidentId]);

  const filteredIncidents = incidents.filter((incident) => {
    const query = searchQuery.trim().toLowerCase();

    const matchesState =
      stateFilter === "all" || incident.state === stateFilter;

    const matchesSeverity =
      severityFilter === "all" || incident.severity === severityFilter;

    const matchesSearch =
      !query ||
      incident.incident_id.toLowerCase().includes(query) ||
      (incident.sku_id
        ? incident.sku_id.toLowerCase().includes(query) ||
          formatProductLabel(incident.sku_id, productNames)
            .toLowerCase()
            .includes(query)
        : false) ||
      (incident.warehouse_id
        ? incident.warehouse_id.toLowerCase().includes(query) ||
          formatWarehouseLabel(incident.warehouse_id, warehouseNames)
            .toLowerCase()
            .includes(query)
        : false);

    return matchesState && matchesSeverity && matchesSearch;
  });

  const stateOrder: Record<string, number> = {
    open: 0,
    updated: 1,
    resolved: 2,
  };

  const sortedIncidents = [...filteredIncidents].sort((a, b) => {
    const aOrder = stateOrder[a.state] ?? 3;
    const bOrder = stateOrder[b.state] ?? 3;

    if (aOrder !== bOrder) {
      return aOrder - bOrder;
    }

    return b.last_seen.localeCompare(a.last_seen);
  });

  const selectStyle: CSSProperties = {
    background: colors.surface,
    color: colors.text,
    border: `1px solid ${colors.border}`,
    borderRadius: radius.sm,
    padding: `${space.sm}px ${space.md}px`,
    minWidth: 180,
    minHeight: 40,
    fontSize: 14,
  };

  const headerCellStyle: CSSProperties = {
    padding: `${space.md}px ${space.lg}px`,
    borderBottom: `1px solid ${colors.border}`,
    textAlign: "left",
    fontWeight: 600,
    fontSize: 13,
    whiteSpace: "nowrap",
    background: colors.surface,
  };

  const bodyCellStyle: CSSProperties = {
    padding: `${space.md}px ${space.lg}px`,
    borderBottom: `1px solid ${colors.border}`,
    textAlign: "left",
    fontSize: 13,
    whiteSpace: "nowrap",
  };

  const badgeStyle = (value: string): CSSProperties => ({
    display: "inline-block",
    color: value,
    background: `${value}1F`,
    borderRadius: radius.md,
    padding: `${space.xs}px ${space.sm}px`,
    fontSize: 12,
    fontWeight: 600,
  });

  const summaryCardStyle: CSSProperties = {
    background: colors.surface,
    border: `1px solid ${colors.border}`,
    borderRadius: radius.md,
    padding: space.md,
    flex: "1 1 150px",
  };

  return (
    <main
      style={{
        background: colors.bg,
        color: colors.text,
        minHeight: "100vh",
        padding: space.lg,
        boxSizing: "border-box",
      }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: space.lg,
          marginBottom: space.lg,
        }}
      >
        <div>
          <h1
            style={{
              margin: 0,
              fontSize: 30,
              fontWeight: 700,
              lineHeight: 1.2,
            }}
          >
            Anomaly Incidents
          </h1>

          <p
            style={{
              color: colors.textMuted,
              fontSize: 14,
              margin: `${space.sm}px 0 0`,
            }}
          >
            Monitor grouped anomaly incidents and their latest status.
          </p>
        </div>

        <Link
          to="/"
          style={{
            color: colors.text,
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: `${space.sm}px ${space.lg}px`,
            textDecoration: "none",
            fontWeight: 500,
            fontSize: 14,
          }}
        >
          ← Dashboard
        </Link>
      </header>

      <section
        aria-label="Incident summary"
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: space.md,
          marginBottom: space.lg,
        }}
      >
        {[
          { label: "Total incidents", count: totalIncidents },
          { label: "Open", count: openIncidents },
          { label: "Updated", count: updatedIncidents },
          { label: "Resolved", count: resolvedIncidents },
        ].map((item) => (
          <div key={item.label} style={summaryCardStyle}>
            <p
              style={{
                color: colors.textMuted,
                fontSize: 13,
                margin: 0,
              }}
            >
              {item.label}
            </p>
            <p
              style={{
                fontSize: 24,
                fontWeight: 700,
                margin: `${space.xs}px 0 0`,
              }}
            >
              {item.count}
            </p>
          </div>
        ))}
      </section>

      <div
        role="status"
        style={{
          background: colors.surface,
          border: `1px solid ${colors.border}`,
          borderRadius: radius.md,
          padding: space.md,
          marginBottom: space.lg,
          color: colors.textMuted,
          fontSize: 13,
        }}
      >
        Live only: history not available yet
      </div>

      <section
        aria-label="Incident filters"
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: space.md,
          marginBottom: space.lg,
          alignItems: "flex-end",
        }}
      >
        <label>
          <span
            style={{
              display: "block",
              marginBottom: space.xs,
              fontSize: 13,
              fontWeight: 500,
            }}
          >
            Search
          </span>
          <input
            type="text"
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            placeholder="Search incidents..."
            style={{
              ...selectStyle,
              width: 220,
              boxSizing: "border-box",
            }}
          />
        </label>

        <label>
          <span
            style={{
              display: "block",
              marginBottom: space.xs,
              fontSize: 13,
              fontWeight: 500,
            }}
          >
            State
          </span>
          <select
            value={stateFilter}
            onChange={(event) =>
              setStateFilter(event.target.value as StateFilter)
            }
            style={selectStyle}
          >
            <option value="all">All states</option>
            <option value="open">Open</option>
            <option value="updated">Updated</option>
            <option value="resolved">Resolved</option>
          </select>
        </label>

        <label>
          <span
            style={{
              display: "block",
              marginBottom: space.xs,
              fontSize: 13,
              fontWeight: 500,
            }}
          >
            Severity
          </span>
          <select
            value={severityFilter}
            onChange={(event) =>
              setSeverityFilter(event.target.value as SeverityFilter)
            }
            style={selectStyle}
          >
            <option value="all">All severities</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>
      </section>

      <section
        aria-label="Incident list"
        style={{
          background: colors.surface,
          border: `1px solid ${colors.border}`,
          borderRadius: radius.md,
          overflowX: "auto",
        }}
      >
        <table
          style={{
            width: "100%",
            borderCollapse: "collapse",
            minWidth: 1050,
          }}
        >
          <thead>
            <tr>
              {[
                "Incident",
                "SKU",
                "Warehouse",
                "Type",
                "State",
                "Severity",
                "Anomaly count",
                "First seen",
                "Last seen",
              ].map((heading) => (
                <th key={heading} scope="col" style={headerCellStyle}>
                  {heading}
                </th>
              ))}
            </tr>
          </thead>

          <tbody>
            {sortedIncidents.map((incident) => (
              <tr key={incident.incident_id}>
                <td style={bodyCellStyle}>
                  <button
                    type="button"
                    onClick={() => setSelectedIncidentId(incident.incident_id)}
                    style={{
                      background: "transparent",
                      border: 0,
                      color: colors.primary,
                      cursor: "pointer",
                      textDecoration: "underline",
                      padding: 0,
                      font: "inherit",
                      fontWeight: 600,
                    }}
                    aria-label={`View incident ${incident.incident_id}`}
                  >
                    {incident.incident_id}
                  </button>
                </td>

                <td style={bodyCellStyle}>
                  {incident.sku_id
                    ? formatProductLabel(incident.sku_id, productNames)
                    : "—"}
                </td>
                <td style={bodyCellStyle}>
                  {incident.warehouse_id
                    ? formatWarehouseLabel(incident.warehouse_id, warehouseNames)
                    : "—"}
                  <span
                    style={{
                      display: "block",
                      color: colors.textMuted,
                      fontSize: 11,
                      marginTop: 3,
                    }}
                  >
                    {incident.warehouse_id ?? "—"}
                  </span>
                </td>
                <td style={bodyCellStyle}>{getTypeLabel(incident.type)}</td>
                <td style={bodyCellStyle}>
                  <span style={badgeStyle(getStateColor(incident.state))}>
                    {getStateLabel(incident.state)}
                  </span>
                </td>
                <td style={bodyCellStyle}>
                  <span style={badgeStyle(getSeverityColor(incident.severity))}>
                    {getSeverityLabel(incident.severity)}
                  </span>
                </td>
                <td style={bodyCellStyle}>{incident.anomaly_count}</td>
                <td style={bodyCellStyle}>{incident.first_seen}</td>
                <td style={bodyCellStyle}>{incident.last_seen}</td>
              </tr>
            ))}
          </tbody>
        </table>

        {sortedIncidents.length === 0 && (
          <p
            style={{
              textAlign: "center",
              color: colors.textMuted,
              padding: space.xl,
              fontSize: 14,
            }}
          >
            {incidents.length === 0
              ? "No incidents received yet."
              : "No incidents match the selected filters or search."}
          </p>
        )}
      </section>

      <p
        style={{
          color: colors.textMuted,
          marginTop: space.md,
          fontSize: 13,
        }}
      >
        Showing {sortedIncidents.length} of {incidents.length} incidents
      </p>

      {selectedIncident && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 1000,
            background: colors.overlayBlack30,
            display: "flex",
            justifyContent: "flex-end",
          }}
        >
          <aside
            role="dialog"
            aria-modal="true"
            aria-labelledby="incident-detail-title"
            style={{
              background: colors.surface,
              color: colors.text,
              borderLeft: `1px solid ${colors.border}`,
              width: "min(440px, 100%)",
              height: "100%",
              overflowY: "auto",
              padding: space.lg,
              boxSizing: "border-box",
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: space.md,
              }}
            >
              <h2
                id="incident-detail-title"
                style={{ fontSize: 20, margin: 0 }}
              >
                Incident Details
              </h2>

              <button
                ref={closeButtonRef}
                type="button"
                onClick={() => setSelectedIncidentId(null)}
                aria-label="Close incident details"
                style={{
                  background: colors.surface,
                  color: colors.text,
                  border: `1px solid ${colors.border}`,
                  borderRadius: radius.sm,
                  padding: space.sm,
                  cursor: "pointer",
                  fontSize: 14,
                }}
              >
                Close
              </button>
            </div>

            <dl>
              {[
                ["Incident ID", selectedIncident.incident_id],
                [
                  "SKU",
                  selectedIncident.sku_id
                    ? formatProductLabel(selectedIncident.sku_id, productNames)
                    : "—",
                ],
                [
                  "Warehouse",
                  selectedIncident.warehouse_id
                    ? formatWarehouseLabel(
                        selectedIncident.warehouse_id,
                        warehouseNames,
                      )
                    : "—",
                ],
                ["Warehouse ID", selectedIncident.warehouse_id ?? "—"],
                ["Type", getTypeLabel(selectedIncident.type)],
                ["State", getStateLabel(selectedIncident.state)],
                ["Severity", getSeverityLabel(selectedIncident.severity)],
                ["First seen", selectedIncident.first_seen],
                ["Last seen", selectedIncident.last_seen],
                ["Anomaly count", String(selectedIncident.anomaly_count)],
                ["Last event ID", selectedIncident.event_id],
                ["Last event time", selectedIncident.occurred_at],
              ].map(([label, value]) => (
                <div
                  key={label}
                  style={{
                    padding: `${space.md}px 0`,
                    borderBottom: `1px solid ${colors.border}`,
                  }}
                >
                  <dt
                    style={{
                      color: colors.textMuted,
                      fontSize: 13,
                    }}
                  >
                    {label}
                  </dt>
                  <dd
                    style={{
                      margin: `${space.xs}px 0 0`,
                      fontSize: 14,
                      overflowWrap: "anywhere",
                    }}
                  >
                    {value}
                  </dd>
                </div>
              ))}
            </dl>
          </aside>
        </div>
      )}
    </main>
  );
}
