import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import type { Incident } from "../types/incident";
import { formatProductLabel, formatWarehouseLabel } from "../api/inventory";
import { colors, radius, space } from "../tokens";
import {
  parseIncidentUrlState,
  updateIncidentUrl,
  type IncidentSort,
} from "../utils/dashboardUrlState";
import { formatDateTime, formatNumber } from "../utils/formatting";

interface IncidentsProps {
  incidents: Incident[];
  productNames: Record<string, string>;
  warehouseNames: Record<string, string>;
}

type StateFilter = "all" | "open" | "updated" | "resolved";
type SeverityFilter = "all" | "high" | "medium" | "low";

function getStateLabel(state: string, t:TFunction): string {
  switch (state) {
    case "open":
      return t("incidents.states.open");
    case "updated":
      return t("incidents.states.updated");
    case "resolved":
      return t("incidents.states.resolved");
    default:
      return t("incidents.unknownValue", { value: state });
  }
}

function getSeverityLabel(severity: string, t:TFunction): string {
  switch (severity) {
    case "high":
      return t("incidents.severities.high");
    case "medium":
      return t("incidents.severities.medium");
    case "low":
      return t("incidents.severities.low");
    default:
      return t("incidents.unknownValue", { value: severity });
  }
}

function getTypeLabel(type: string, t:TFunction): string {
  switch (type) {
    case "spike":
      return t("incidents.types.spike");
    case "drop":
      return t("incidents.types.drop");
    default:
      return t("incidents.unknownValue", { value: type });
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
  const { t } = useTranslation();

  const [initialUrlState] = useState(() =>
    parseIncidentUrlState(window.location.search),
  );
  const [stateFilter, setStateFilter] = useState<StateFilter>(
    initialUrlState.state,
  );
  const [severityFilter, setSeverityFilter] = useState<SeverityFilter>(
    initialUrlState.severity,
  );

  const [warehouseFilter, setWarehouseFilter] = useState(
    initialUrlState.warehouse || "All",
  );
  const [startDate, setStartDate] = useState(initialUrlState.startDate || "");
  const [endDate, setEndDate] = useState(initialUrlState.endDate || "");

  const [searchQuery, setSearchQuery] = useState(initialUrlState.search);
  const [selectedIncidentId, setSelectedIncidentId] = useState<string | null>(
    initialUrlState.incident || null,
  );
  const [sortOrder, setSortOrder] = useState<IncidentSort>(
    initialUrlState.sort,
  );

  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    function handlePopState() {
      const urlState = parseIncidentUrlState(window.location.search);

      setStateFilter(urlState.state);
      setSeverityFilter(urlState.severity);
      setWarehouseFilter(urlState.warehouse || "All");
      setStartDate(urlState.startDate || "");
      setEndDate(urlState.endDate || "");
      setSearchQuery(urlState.search);
      setSortOrder(urlState.sort);
      setSelectedIncidentId(urlState.incident || null);
    }

    window.addEventListener("popstate", handlePopState);

    return () => {
      window.removeEventListener("popstate", handlePopState);
    };
  }, []);

  function updateIncidentFilters(update: {
    state?: StateFilter;
    severity?: SeverityFilter;
    warehouse?: string;
    startDate?: string;
    endDate?: string;
    sort?: IncidentSort;
  }) {
    updateIncidentUrl(update, "push");

    if (update.state !== undefined) setStateFilter(update.state);
    if (update.severity !== undefined) setSeverityFilter(update.severity);
    if (update.warehouse !== undefined) setWarehouseFilter(update.warehouse);
    if (update.startDate !== undefined) setStartDate(update.startDate);
    if (update.endDate !== undefined) setEndDate(update.endDate);
    if (update.sort !== undefined) setSortOrder(update.sort);
  }

  function openIncident(incidentId: string) {
    updateIncidentUrl({ incident: incidentId }, "push");
    setSelectedIncidentId(incidentId);
  }

  function closeIncident() {
    updateIncidentUrl({ incident: "" }, "replace");
    setSelectedIncidentId(null);
  }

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
        updateIncidentUrl({ incident: "" }, "replace");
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

    const matchesWarehouse =
      warehouseFilter === "All" || incident.warehouse_id === warehouseFilter;

    const incidentDate = incident.first_seen.slice(0, 10);

    const matchesStartDate = !startDate || incidentDate >= startDate;

    const matchesEndDate = !endDate || incidentDate <= endDate;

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

    return (
      matchesState &&
      matchesSeverity &&
      matchesWarehouse &&
      matchesStartDate &&
      matchesEndDate &&
      matchesSearch
    );
  });

  const severityOrder: Record<string, number> = {
    high: 0,
    medium: 1,
    low: 2,
  };

  const sortedIncidents = [...filteredIncidents].sort((a, b) => {
    if (a.state === "resolved" && b.state !== "resolved") return 1;
    if (a.state !== "resolved" && b.state === "resolved") return -1;

    switch (sortOrder) {
      case "lastSeen-asc":
        return a.last_seen.localeCompare(b.last_seen);

      case "lastSeen-desc":
        return b.last_seen.localeCompare(a.last_seen);

      case "severity-asc":
        return (
          (severityOrder[a.severity] ?? 3) - (severityOrder[b.severity] ?? 3)
        );

      case "severity-desc":
        return (
          (severityOrder[b.severity] ?? 3) - (severityOrder[a.severity] ?? 3)
        );

      default:
        return 0;
    }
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

  const summaryItems = [
    { key: "total", label: t("incidents.summary.total"), count: totalIncidents },
    { key: "open", label: t("incidents.summary.open"), count: openIncidents },
    {
      key: "updated",
      label: t("incidents.summary.updated"),
      count: updatedIncidents,
    },
    {
      key: "resolved",
      label: t("incidents.summary.resolved"),
      count: resolvedIncidents,
    },
  ];

  const tableHeadings = [
    { key: "incident", label: t("incidents.table.incident") },
    { key: "sku", label: t("incidents.table.sku") },
    { key: "warehouse", label: t("incidents.table.warehouse") },
    { key: "type", label: t("incidents.table.type") },
    { key: "state", label: t("incidents.table.state") },
    { key: "severity", label: t("incidents.table.severity") },
    { key: "anomalyCount", label: t("incidents.table.anomalyCount") },
    { key: "firstSeen", label: t("incidents.table.firstSeen") },
    { key: "lastSeen", label: t("incidents.table.lastSeen") },
  ];

  const detailItems: { key: string; label: string; value: string }[] =
    selectedIncident
      ? [
          {
            key: "incidentId",
            label: t("incidents.details.incidentId"),
            value: selectedIncident.incident_id,
          },
          {
            key: "sku",
            label: t("incidents.details.sku"),
            value: selectedIncident.sku_id
              ? formatProductLabel(selectedIncident.sku_id, productNames)
              : "—",
          },
          {
            key: "warehouse",
            label: t("incidents.details.warehouse"),
            value: selectedIncident.warehouse_id
              ? formatWarehouseLabel(
                  selectedIncident.warehouse_id,
                  warehouseNames,
                )
              : "—",
          },
          {
            key: "warehouseId",
            label: t("incidents.details.warehouseId"),
            value: selectedIncident.warehouse_id ?? "—",
          },
          {
            key: "type",
            label: t("incidents.details.type"),
            value: getTypeLabel(selectedIncident.type, t),
          },
          {
            key: "state",
            label: t("incidents.details.state"),
            value: getStateLabel(selectedIncident.state, t),
          },
          {
            key: "severity",
            label: t("incidents.details.severity"),
            value: getSeverityLabel(selectedIncident.severity, t),
          },
          {
            key: "firstSeen",
            label: t("incidents.details.firstSeen"),
            value: formatDateTime(selectedIncident.first_seen),
          },
          {
            key: "lastSeen",
            label: t("incidents.details.lastSeen"),
            value: formatDateTime(selectedIncident.last_seen),
          },
          {
            key: "anomalyCount",
            label: t("incidents.details.anomalyCount"),
            value: formatDateTime(selectedIncident.anomaly_count),
          },
          {
            key: "lastEventId",
            label: t("incidents.details.lastEventId"),
            value: selectedIncident.event_id,
          },
          {
            key: "lastEventTime",
            label: t("incidents.details.lastEventTime"),
            value: formatDateTime(selectedIncident.occurred_at),
          },
        ]
      : [];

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
            {t("incidents.title")}
          </h1>

          <p
            style={{
              color: colors.textMuted,
              fontSize: 14,
              margin: `${space.sm}px 0 0`,
            }}
          >
            {t("incidents.description")}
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
          {t("incidents.dashboard")}
        </Link>
      </header>

      <section
        aria-label={t("incidents.summaryLabel")}
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: space.md,
          marginBottom: space.lg,
        }}
      >
        {summaryItems.map((item) => (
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
              {formatNumber(item.count)}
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
        {t("incidents.liveOnly")}
      </div>

      <section
        aria-label={t("incidents.filtersLabel")}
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
            {t("incidents.search")}
          </span>
          <input
            type="text"
            value={searchQuery}
            onChange={(event) => {
              const value = event.target.value.slice(0, 200);
              setSearchQuery(value);
              updateIncidentUrl({ search: value }, "replace");
            }}
            placeholder={t("incidents.searchPlaceholder")}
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
            {t("incidents.state")}
          </span>
          <select
            value={stateFilter}
            onChange={(event) =>
              updateIncidentFilters({
                state: event.target.value as StateFilter,
              })
            }
            style={selectStyle}
          >
            <option value="all">{t("incidents.allStates")}</option>
            <option value="open">{t("incidents.states.open")}</option>
            <option value="updated">{t("incidents.states.updated")}</option>
            <option value="resolved">{t("incidents.states.resolved")}</option>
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
            {t("incidents.severity")}
          </span>
          <select
            value={severityFilter}
            onChange={(event) =>
              updateIncidentFilters({
                severity: event.target.value as SeverityFilter,
              })
            }
            style={selectStyle}
          >
            <option value="all">{t("incidents.allSeverities")}</option>
            <option value="high">{t("incidents.severities.high")}</option>
            <option value="medium">{t("incidents.severities.medium")}</option>
            <option value="low">{t("incidents.severities.low")}</option>
          </select>
        </label>
        <label>
          <span
            style={{ display: "block", marginBottom: space.xs, fontSize: 13 }}
          >
            {t("incidents.warehouse")}
          </span>
          <select
            value={warehouseFilter}
            onChange={(event) =>
              updateIncidentFilters({ warehouse: event.target.value })
            }
            style={selectStyle}
          >
            <option value="All">{t("incidents.allWarehouses")}</option>
            {[
              ...new Set(
                incidents
                  .map((incident) => incident.warehouse_id)
                  .filter(
                    (warehouseId): warehouseId is string =>
                      typeof warehouseId === "string" && warehouseId.length > 0,
                  ),
              ),
            ]
              .sort()
              .map((warehouseId) => (
                <option key={warehouseId} value={warehouseId}>
                  {formatWarehouseLabel(warehouseId, warehouseNames)}
                </option>
              ))}
          </select>
        </label>

        <label>
          <span
            style={{ display: "block", marginBottom: space.xs, fontSize: 13 }}
          >
            {t("incidents.startDate")}
          </span>
          <input
            type="date"
            value={startDate}
            max={endDate || undefined}
            onChange={(event) =>
              updateIncidentFilters({ startDate: event.target.value })
            }
            style={selectStyle}
          />
        </label>

        <label>
          <span
            style={{ display: "block", marginBottom: space.xs, fontSize: 13 }}
          >
            {t("incidents.endDate")}
          </span>
          <input
            type="date"
            value={endDate}
            min={startDate || undefined}
            onChange={(event) =>
              updateIncidentFilters({ endDate: event.target.value })
            }
            style={selectStyle}
          />
        </label>

        <label>
          <span
            style={{ display: "block", marginBottom: space.xs, fontSize: 13 }}
          >
            {t("incidents.sortBy")}
          </span>
          <select
            value={sortOrder}
            onChange={(event) =>
              updateIncidentFilters({
                sort: event.target.value as IncidentSort,
              })
            }
            style={selectStyle}
          >
            <option value="lastSeen-desc">{t("incidents.sort.latest")}</option>
            <option value="lastSeen-asc">{t("incidents.sort.oldest")}</option>
            <option value="severity-desc">{t("incidents.sort.highestSeverity")}</option>
            <option value="severity-asc">{t("incidents.sort.lowestSeverity")}</option>
          </select>
        </label>
      </section>

      <section
        aria-label={t("incidents.listLabel")}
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
              {tableHeadings.map((heading) => (
                <th key={heading.key} scope="col" style={headerCellStyle}>
                  {heading.label}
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
                    onClick={() => openIncident(incident.incident_id)}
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
                    aria-label={t("incidents.viewIncident", {
                      id: incident.incident_id,
                    })}
                  >
                    {incident.incident_id}
                  </button>
                </td>

                <td style={bodyCellStyle}>
                  {incident.sku_id
                    ? formatProductLabel(incident.sku_id, productNames)
                    : t("common.notAvailable")}
                </td>
                <td style={bodyCellStyle}>
                  {incident.warehouse_id
                    ? formatWarehouseLabel(
                        incident.warehouse_id,
                        warehouseNames,
                      )
                    : t("common.notAvailable")}
                  <span
                    style={{
                      display: "block",
                      color: colors.textMuted,
                      fontSize: 11,
                      marginTop: 3,
                    }}
                  >
                    {incident.warehouse_id ?? t("common.notAvailable")}
                  </span>
                </td>
                <td style={bodyCellStyle}>{getTypeLabel(incident.type, t)}</td>
                <td style={bodyCellStyle}>
                  <span style={badgeStyle(getStateColor(incident.state))}>
                    {getStateLabel(incident.state, t)}
                  </span>
                </td>
                <td style={bodyCellStyle}>
                  <span style={badgeStyle(getSeverityColor(incident.severity))}>
                    {getSeverityLabel(incident.severity, t)}
                  </span>
                </td>
                <td style={bodyCellStyle}>{formatNumber(incident.anomaly_count)}</td>
                <td style={bodyCellStyle}>{formatDateTime(incident.first_seen)}</td>
                <td style={bodyCellStyle}>{formatDateTime(incident.last_seen)}</td>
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
              ? t("incidents.emptyInitial")
              : t("incidents.emptyFiltered")}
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
        {t("incidents.showingCount", {
          shown: formatNumber(sortedIncidents.length),
          total: formatNumber(incidents.length),
        })}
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
                flexWrap: "wrap",
              }}
            >
              <h2
                id="incident-detail-title"
                style={{ fontSize: 20, margin: 0 }}
              >
                {t("incidents.detailsTitle")}
              </h2>

              <button
                ref={closeButtonRef}
                type="button"
                onClick={closeIncident}
                aria-label={t("incidents.closeDetails")}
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
                {t("incidents.close")}
              </button>
            </div>

            <dl>
              {detailItems.map((item) => (
                <div
                  key={item.key}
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
                    {item.label}
                  </dt>
                  <dd
                    style={{
                      margin: `${space.xs}px 0 0`,
                      fontSize: 14,
                      overflowWrap: "anywhere",
                    }}
                  >
                    {item.value}
                  </dd>
                </div>
              ))}
            </dl>
          </aside>
        </div>
      )}
      {selectedIncidentId && !selectedIncident && incidents.length > 0 && (
        <div
          role="alert"
          style={{
            position: "fixed",
            right: space.lg,
            bottom: space.lg,
            zIndex: 1100,
            background: colors.surface,
            color: colors.text,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: space.lg,
          }}
        >
          <p>{t("incidents.notFound", { id: selectedIncidentId })}</p>

          <button type="button" onClick={closeIncident}>
            {t("incidents.close")}
          </button>
        </div>
      )}
    </main>
  );
}
