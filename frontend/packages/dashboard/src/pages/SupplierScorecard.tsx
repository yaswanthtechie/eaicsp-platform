import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { Link } from "react-router-dom";
import type { AuthSession } from "../api/auth";

import {
  fetchSupplierScorecard,
  type SupplierScorecardRow,
} from "../api/supplierScorecard";

import { useOnlineStatus } from "../hooks/useOnlineStatus";
import {
  getSupplierScorecardSnapshot,
  saveSupplierScorecardSnapshot,
} from "../utils/supplierScorecardSnapshot";
import OfflineBanner from "../components/OfflineBanner";

import { colors, radius, space } from "../tokens";
import {
  DEFAULT_SUPPLIER_URL_STATE,
  parseSupplierUrlState,
  updateSupplierUrl,
  type SupplierSortKey,
} from "../utils/dashboardUrlState";

type SortDirection = "asc" | "desc";

type SortKey = SupplierSortKey;

interface SortConfig {
  key: SortKey;
  direction: SortDirection;
}

const PAGE_SIZE = 10;

const TIER_ORDER: Record<string, number> = {
  Low: 1,
  Medium: 2,
  High: 3,
  Critical: 4,
};

interface SupplierScorecardProps {
  onAuthSessionRefreshed?: (session: AuthSession) => void;
  onLogout?: () => void;
}

const SORT_HEADERS: { key: SortKey; label: string }[] = [
  { key: "supplier_name", label: "Supplier" },
  { key: "score", label: "Risk score" },
  { key: "tier", label: "Risk tier" },
  { key: "on_time_delivery_percent", label: "On-time delivery" },
  { key: "incident_count", label: "Incidents (12 months)" },
];

function getIncidentCount(row: SupplierScorecardRow): number | null {
  const features = row.risk?.client_risk_features;

  if (!features) return null;

  return (
    (features.quality_incidents_12m ?? 0) +
    (features.delay_incidents_12m ?? 0) +
    (features.dispute_incidents_12m ?? 0) +
    (features.other_incidents_12m ?? 0)
  );
}

function getTierBadgeStyle(tier: string | null | undefined) {
  switch (tier) {
    case "Critical":
      return {
        color: colors.dangerText,
        background: colors.dangerAlpha12,
      };

    case "High":
      return {
        color: colors.warning,
        background: colors.bg,
      };

    case "Medium":
      return {
        color: colors.info,
        background: colors.bg,
      };

    case "Low":
      return {
        color: colors.success,
        background: colors.successAlpha12,
      };

    default:
      return {
        color: colors.textMuted,
        background: colors.bg,
      };
  }
}

function getScoreDisplay(score: number | null | undefined): string {
  return score == null ? "Unavailable" : score.toFixed(1);
}

// fetchSupplierScorecard wraps the real error, so look through the cause chain.
function shouldUseSnapshot(error: unknown): boolean {
  let current: unknown = error;

  while (typeof current === "object" && current !== null) {
    // A network failure (TypeError) or a timeout (AbortError).
    if (current instanceof TypeError || (current as Error).name === "AbortError") {
      return true;
    }

    const status = (current as { status?: unknown }).status;
    if (typeof status === "number") {
      return status >= 500 && status <= 599;
    }

    current = (current as { cause?: unknown }).cause;
  }

  return false;
}

const tableCellStyle: CSSProperties = {
  padding: `${space.md}px`,
  borderBottom: `1px solid ${colors.border}`,
  textAlign: "left",
  color: colors.text,
  verticalAlign: "middle",
};

const buttonStyle: CSSProperties = {
  background: colors.surface,
  color: colors.text,
  border: `1px solid ${colors.border}`,
  borderRadius: radius.md,
  padding: `${space.sm}px ${space.md}px`,
  cursor: "pointer",
  fontSize: 14,
};

export default function SupplierScorecard({
  onAuthSessionRefreshed,
  onLogout,
}: SupplierScorecardProps) {

  const initialUrlState = useMemo(
    () => parseSupplierUrlState(window.location.search),
    [],
  );
  const [rows, setRows] = useState<SupplierScorecardRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [showingCachedData, setShowingCachedData] = useState(false);
  const isOnline = useOnlineStatus();

  const [searchQuery, setSearchQuery] = useState(initialUrlState.search);

  const [expandedSupplier, setExpandedSupplier] = useState<string | null>(initialUrlState.supplier || null);

  const [sortConfig, setSortConfig] = useState<SortConfig>({
    key: initialUrlState.sort,
    direction: initialUrlState.direction,
  });

  const [currentPage, setCurrentPage] = useState(initialUrlState.page);

  useEffect(() => {
    const handlePopState = () => {
      const urlState = parseSupplierUrlState(window.location.search);

      setSearchQuery(urlState.search);
      setSortConfig({
        key: urlState.sort,
        direction: urlState.direction,
      });
      setExpandedSupplier(urlState.supplier || null);
      setCurrentPage(urlState.page);
    };

    window.addEventListener("popstate", handlePopState);

    return () => {
      window.removeEventListener("popstate", handlePopState);
    };
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const data = await fetchSupplierScorecard(onAuthSessionRefreshed);
      saveSupplierScorecardSnapshot(data);
      setRows(data);
      setSavedAt(new Date().toISOString());
      setShowingCachedData(false);
    } catch (err) {
      if (shouldUseSnapshot(err)) {
        const snapshot = getSupplierScorecardSnapshot();

        if (snapshot) {
          setRows(snapshot.rows);
          setSavedAt(snapshot.savedAt);
          setShowingCachedData(true);
          setError(null);
        } else {
          setShowingCachedData(false);
          setError(
            err instanceof Error ? err.message : "Unable to load supplier data.",
          );
        }
      } else {
        setShowingCachedData(false);
        setError(
          err instanceof Error
            ? err.message
            : "Unable to load supplier data.",
        );
      }
    } finally {
      setLoading(false);
    }
  }, [onAuthSessionRefreshed]);

  useEffect(() => {
    let cancelled = false;

    async function loadInitialData() {
      try {
        const data = await fetchSupplierScorecard(onAuthSessionRefreshed);

        if (!cancelled) {
          saveSupplierScorecardSnapshot(data);
          setRows(data);
          setSavedAt(new Date().toISOString());
          setShowingCachedData(false);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) {
          if (shouldUseSnapshot(err)) {
            const snapshot = getSupplierScorecardSnapshot();

            if (snapshot) {
              setRows(snapshot.rows);
              setSavedAt(snapshot.savedAt);
              setShowingCachedData(true);
              setError(null);
            } else {
              setShowingCachedData(false);
              setError(
                err instanceof Error
                  ? err.message
                  : "Unable to load supplier data.",
              );
            }
          } else {
            setShowingCachedData(false);
            setError(
              err instanceof Error
                ? err.message
                : "Unable to load supplier data.",
            );
          }
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void loadInitialData();

    return () => {
      cancelled = true;
    };
  }, [onAuthSessionRefreshed]);

  const wasOffline = useRef(false);

  useEffect(() => {
    if (!isOnline) {
      wasOffline.current = true;
      return;
    }

    if (wasOffline.current) {
      wasOffline.current = false;
      void loadData();
    }
  }, [isOnline, loadData]);

  const filteredRows = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();

    if (!query) return rows;

    return rows.filter(
      (row) =>
        row.supplier_name.toLowerCase().includes(query) ||
        row.supplier_id.toLowerCase().includes(query),
    );
  }, [rows, searchQuery]);

  const sortedRows = useMemo(() => {
    return [...filteredRows].sort((a, b) => {
      let valueA: string | number | null;
      let valueB: string | number | null;

      switch (sortConfig.key) {
        case "supplier_name":
          valueA = a.supplier_name;
          valueB = b.supplier_name;
          break;

        case "score":
          valueA = a.risk?.score ?? null;
          valueB = b.risk?.score ?? null;
          break;

        case "tier":
          valueA =
            a.risk?.tier == null ? null : (TIER_ORDER[a.risk.tier] ?? null);
          valueB =
            b.risk?.tier == null ? null : (TIER_ORDER[b.risk.tier] ?? null);
          break;

        case "on_time_delivery_percent":
          valueA = a.on_time_delivery_percent;
          valueB = b.on_time_delivery_percent;
          break;

        case "incident_count":
          valueA = getIncidentCount(a);
          valueB = getIncidentCount(b);
          break;
      }

      // Missing values always stay at the bottom.
      if (valueA == null && valueB == null) {
        return a.supplier_name.localeCompare(b.supplier_name);
      }

      if (valueA == null) return 1;
      if (valueB == null) return -1;

      let difference: number;

      if (
        sortConfig.key === "supplier_name" &&
        typeof valueA === "string" &&
        typeof valueB === "string"
      ) {
        difference = valueA.localeCompare(valueB);
      } else {
        difference = Number(valueA) - Number(valueB);
      }

      if (difference === 0) {
        return a.supplier_name.localeCompare(b.supplier_name);
      }

      return sortConfig.direction === "asc" ? difference : -difference;
    });
  }, [filteredRows, sortConfig]);

  const validExpandedSupplier =
    expandedSupplier &&
    rows.some((row) => row.supplier_id === expandedSupplier)
      ? expandedSupplier
      : null;

  const riskFailures = rows.filter((row) => row.risk_error).length;

  const totalPages = Math.max(1, Math.ceil(sortedRows.length / PAGE_SIZE));

  const validPage = Math.min(currentPage, totalPages);

  const paginatedRows = useMemo(() => {
    const startIndex = (validPage - 1) * PAGE_SIZE;

    return sortedRows.slice(startIndex, startIndex + PAGE_SIZE);
  }, [sortedRows, validPage]);

  const handleSort = (key: SortKey) => {
    const nextSortConfig: SortConfig =
      sortConfig.key === key
        ? {
            key,
            direction: sortConfig.direction === "asc" ? "desc" : "asc",
          }
        : {
            key,
            direction: key === "score" ? "desc" : "asc",
          };

    setSortConfig(nextSortConfig);
    setCurrentPage(1);

    updateSupplierUrl({
      sort: nextSortConfig.key,
      direction: nextSortConfig.direction,
      page: DEFAULT_SUPPLIER_URL_STATE.page,
    });
  };

  const handleSearch = (value: string) => {
    setSearchQuery(value);
    setCurrentPage(1);
    setExpandedSupplier(null);

    updateSupplierUrl(
      {
        search: value.trim(),
        page: DEFAULT_SUPPLIER_URL_STATE.page,
        supplier: "",
      },
      "replace",
    );
  };

  const handlePreviousPage = () => {
    const nextPage = Math.max(1, validPage - 1);

    setCurrentPage(nextPage);
    updateSupplierUrl({ page: nextPage});
  };

  const handleNextPage = () => {
    const nextPage = Math.min(totalPages, validPage + 1);

    setCurrentPage(nextPage);
    updateSupplierUrl({ page: nextPage});
  };

  return (
    <main
      style={{
        minHeight: "100vh",
        background: colors.bg,
        color: colors.text,
        padding: space.lg,
      }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: space.md,
          marginBottom: space.lg,
        }}
      >
        <div style={{ flex: "1 1 300px" }}>
          <h1
            style={{
              margin: 0,
              fontSize: space.xl,
              fontWeight: 700,
            }}
          >
            Supplier Risk Scorecard
          </h1>

          <p
            style={{
              color: colors.textMuted,
              marginTop: space.xs,
            }}
          >
            Supplier risk scores, delivery performance and incident history
          </p>

          <div style={{ marginTop: space.md }}>
            <input
              type="search"
              value={searchQuery}
              onChange={(event) => handleSearch(event.target.value)}
              placeholder="Search supplier name or ID..."
              aria-label="Search suppliers by name or ID"
              style={{
                width: "100%",
                maxWidth: 380,
                boxSizing: "border-box",
                padding: `${space.sm}px ${space.md}px`,
                background: colors.surface,
                color: colors.text,
                border: `1px solid ${colors.border}`,
                borderRadius: radius.md,
                fontSize: 14,
              }}
            />

            <p
              style={{
                color: colors.textMuted,
                fontSize: 12,
                marginTop: space.xs,
              }}
            >
              Showing {sortedRows.length} of {rows.length} suppliers
            </p>
          </div>
        </div>

        <nav
          style={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            gap: space.sm,
          }}
        >
          <Link
            to="/"
            style={{
              ...buttonStyle,
              textDecoration: "none",
            }}
          >
            Executive Dashboard
          </Link>

          {onLogout && (
            <button type="button" onClick={onLogout} style={buttonStyle}>
              Logout
            </button>
          )}
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            style={{
              ...buttonStyle,
              opacity: loading ? 0.6 : 1,
              cursor: loading ? "not-allowed" : "pointer",
            }}
          >
            Refresh
          </button>
        </nav>
      </header>

      {showingCachedData && savedAt && (
        <OfflineBanner
          savedAt={savedAt}
          isOnline={isOnline}
          hasServerError={isOnline}
          onRetry={() => void loadData()}
        />
      )}

      {/* Loading state */}
      {loading && (
        <section
          style={{
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: space.lg,
            color: colors.textMuted,
          }}
        >
          Loading supplier data...
        </section>
      )}

      {/* Error state */}
      {!loading && error && (
        <section
          role="alert"
          style={{
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: space.lg,
          }}
        >
          <p style={{ color: colors.danger }}>{error}</p>

          <button
            type="button"
            onClick={() => void loadData()}
            style={buttonStyle}
          >
            Retry
          </button>
        </section>
      )}

      {!loading && !error && sortedRows.length === 0 && (
        <section
          style={{
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: space.lg,
            color: colors.textMuted,
          }}
        >
          {rows.length === 0
            ? "No suppliers found."
            : "No suppliers match your search."}
        </section>
      )}

      {!loading && !error && riskFailures > 0 && (
        <section
          role="status"
          style={{
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: space.md,
            marginBottom: space.md,
            color: colors.warning,
          }}
        >
          Risk data could not be loaded for {riskFailures} of {rows.length}{" "}
          suppliers. On-time data is shown where available.
        </section>
      )}

      {!loading && !error && sortedRows.length > 0 && (
        <div
          style={{
            overflowX: "auto",
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
          }}
        >
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              minWidth: 850,
            }}
          >
            <thead>
              <tr>
                {SORT_HEADERS.map(({ key, label }) => {
                  const active = sortConfig.key === key;

                  return (
                    <th
                      key={key}
                      scope="col"
                      aria-sort={
                        active
                          ? sortConfig.direction === "asc"
                            ? "ascending"
                            : "descending"
                          : "none"
                      }
                      style={{
                        ...tableCellStyle,
                        color: colors.textMuted,
                        fontWeight: 600,
                        background: colors.surface,
                      }}
                    >
                      <button
                        type="button"
                        onClick={() => handleSort(key)}
                        aria-label={`${label}, ${
                          active
                            ? `currently sorted ${sortConfig.direction === "asc" ? "ascending" : "descending"}`
                            : "not sorted"
                        }`}
                        style={{
                          background: "transparent",
                          border: "none",
                          color: active ? colors.primary : colors.textMuted,
                          fontWeight: 600,
                          fontSize: 13,
                          cursor: "pointer",
                          padding: 0,
                        }}
                      >
                        {label}{" "}
                        {active
                          ? sortConfig.direction === "asc"
                            ? "↑"
                            : "↓"
                          : "↕"}
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>

            <tbody>
              {paginatedRows.map((row) => {
                const isExpanded = validExpandedSupplier === row.supplier_id;

                const tier = row.risk?.tier;
                const incidentCount = getIncidentCount(row);

                return (
                  <Fragment key={row.supplier_id}>
                    <tr>
                      <td style={tableCellStyle}>
                        <button
                          type="button"
                          aria-expanded={isExpanded}
                          aria-label={`${isExpanded ? "Hide" : "Show"} risk reasons for ${row.supplier_name}`}
                          onClick={() => {
                            const nextSupplier = isExpanded ? "" : row.supplier_id;
                              setExpandedSupplier(nextSupplier || null);

                              updateSupplierUrl({
                                supplier: nextSupplier,
                              });
                          }}
                          style={{
                            background: "transparent",
                            border: "none",
                            padding: 0,
                            color: colors.text,
                            fontWeight: 600,
                            fontSize: 14,
                            cursor: "pointer",
                            textAlign: "left",
                          }}
                        >
                          {row.supplier_name}
                        </button>

                        <div
                          style={{
                            color: colors.textMuted,
                            fontSize: 12,
                            marginTop: space.xs,
                          }}
                        >
                          {row.supplier_id}
                        </div>
                      </td>

                      <td style={tableCellStyle}>
                        {getScoreDisplay(row.risk?.score)}
                      </td>

                      <td style={tableCellStyle}>
                        <span
                          style={{
                            ...getTierBadgeStyle(tier),
                            display: "inline-block",
                            padding: `${space.xs}px ${space.sm + 2}px`,
                            borderRadius: radius.md,
                            fontSize: 12,
                            fontWeight: 600,
                            whiteSpace: "nowrap",
                          }}
                        >
                          {tier ?? "Unavailable"}
                        </span>
                      </td>

                      <td style={tableCellStyle}>
                        {row.on_time_delivery_percent == null
                          ? "Not tracked"
                          : `${row.on_time_delivery_percent.toFixed(1)}%`}
                      </td>

                      <td style={tableCellStyle}>
                        {incidentCount == null ? "Unavailable" : incidentCount}
                      </td>
                    </tr>

                    {isExpanded && (
                      <tr>
                        <td
                          colSpan={5}
                          style={{
                            ...tableCellStyle,
                            background: colors.bg,
                            padding: space.lg,
                          }}
                        >
                          <h3
                            style={{
                              marginTop: 0,
                              fontSize: 15,
                            }}
                          >
                            Top risk reasons
                          </h3>

                          {row.risk?.top_reasons?.length ? (
                            <ol
                              style={{
                                paddingLeft: space.lg,
                                lineHeight: 1.8,
                              }}
                            >
                              {row.risk.top_reasons
                                .slice(0, 3)
                                .map((reason, index) => (
                                  <li key={`${index}-${reason}`}>{reason}</li>
                                ))}
                            </ol>
                          ) : (
                            <p style={{ color: colors.textMuted }}>
                              {row.risk_error ?? "No risk reasons available."}
                            </p>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              flexWrap: "wrap",
              gap: space.md,
              padding: space.md,
              borderTop: `1px solid ${colors.border}`,
            }}
          >
            <span
              style={{
                color: colors.textMuted,
                fontSize: 13,
              }}
            >
              Page {validPage} of {totalPages} · {sortedRows.length} suppliers
            </span>

            <div
              style={{
                display: "flex",
                gap: space.sm,
              }}
            >
              <button
                type="button"
                disabled={validPage === 1}
                onClick={handlePreviousPage}
                style={{
                  ...buttonStyle,
                  opacity: validPage === 1 ? 0.5 : 1,
                  cursor: validPage === 1 ? "not-allowed" : "pointer",
                }}
              >
                Previous
              </button>

              <button
                type="button"
                disabled={validPage >= totalPages}
                onClick={handleNextPage}
                style={{
                  ...buttonStyle,
                  opacity: validPage >= totalPages ? 0.5 : 1,
                  cursor: validPage >= totalPages ? "not-allowed" : "pointer",
                }}
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
