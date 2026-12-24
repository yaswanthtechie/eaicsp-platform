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
import { useTranslation } from "react-i18next";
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
import { formatDecimalNumber, formatPercentage } from "../utils/formatting";
import { translateApiError } from "../utils/apiErrorTranslation";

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

const SORT_HEADERS: { key: SortKey; translationKey: string }[] = [
  { key: "supplier_name", translationKey: "supplier" },
  { key: "score", translationKey: "riskScore" },
  { key: "tier", translationKey: "riskTier" },
  { key: "on_time_delivery_percent", translationKey: "onTimeDelivery" },
  { key: "incident_count", translationKey: "incidents" },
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

function getTierLabel(
  tier: string | null | undefined,
  t: (key: string) => string,
): string {
  if (!tier) return t("supplierScorecard.unavailable");

  switch (tier) {
    case "Low":
      return t("supplierScorecard.tiers.low");
    case "Medium":
      return t("supplierScorecard.tiers.medium");
    case "High":
      return t("supplierScorecard.tiers.high");
    case "Critical":
      return t("supplierScorecard.tiers.critical");
    default:
      return tier;
  }
}

function getScoreDisplay(
  score: number | null | undefined,
  t: (key: string) => string,
): string {
  return score == null ? t("supplierScorecard.unavailable") : formatDecimalNumber(score, 1);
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
  const { t } = useTranslation();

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
            translateApiError(err, t, "supplierScorecard.loadError"),
          );
        }
      } else {
        setShowingCachedData(false);
        setError(
          translateApiError(err, t, "supplierScorecard.loadError"),
        );
      }
    } finally {
      setLoading(false);
    }
  }, [onAuthSessionRefreshed, t]);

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
                translateApiError(err, t, "supplierScorecard.loadError"),
              );
            }
          } else {
            setShowingCachedData(false);
            setError(
              translateApiError(err, t, "supplierScorecard.loadError"),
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
  }, [onAuthSessionRefreshed, t]);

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
            {t("supplierScorecard.title")}
          </h1>

          <p
            style={{
              color: colors.textMuted,
              marginTop: space.xs,
            }}
          >
            {t("supplierScorecard.description")}
          </p>

          <div style={{ marginTop: space.md }}>
            <input
              type="search"
              value={searchQuery}
              onChange={(event) => handleSearch(event.target.value)}
              placeholder={t("supplierScorecard.searchPlaceholder")}
              aria-label={t("supplierScorecard.searchLabel")}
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
              {t("supplierScorecard.showingSuppliers", {
                shown: sortedRows.length,
                total: rows.length,
              })}
            </p>
          </div>
        </div>

        <nav
          aria-label={t("supplierScorecard.navigation")}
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
            {t("supplierScorecard.dashboard")}
          </Link>

          {onLogout && (
            <button type="button" onClick={onLogout} style={buttonStyle}>
              {t("app.logout")}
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
            {t("supplierScorecard.refresh")}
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
          aria-live="polite"
          style={{
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: space.lg,
            color: colors.textMuted,
          }}
        >
          {t("supplierScorecard.loading")}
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
            {t("common.retry")}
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
            ? t("supplierScorecard.noSuppliers")
            : t("supplierScorecard.noSearchResults")}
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
          {t("supplierScorecard.riskDataWarning", {
            failed: riskFailures,
            total: rows.length,
          })}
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
                {SORT_HEADERS.map(({ key, translationKey }) => {
                  const active = sortConfig.key === key;
                  const label = t(`supplierScorecard.columns.${translationKey}`);

                  const sortDirectionLabel =
                    sortConfig.direction === "asc"
                      ? t("supplierScorecard.ascending")
                      : t("supplierScorecard.descending");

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
                        aria-label={t("supplierScorecard.sortColumn", {
                          label,
                          status: active
                            ? t("supplierScorecard.currentlySorted", {
                                direction: sortDirectionLabel,
                              })
                            : t("supplierScorecard.notSorted"),
                        })}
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
                            ? String.fromCharCode(8593)
                            : String.fromCharCode(8595)
                          : String.fromCharCode(8597)}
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
                          aria-label={t(
                            "supplierScorecard.toggleRiskReasons",
                            {
                              action: isExpanded
                                ? t("supplierScorecard.hide")
                                : t("supplierScorecard.show"),
                              supplier: row.supplier_name,
                            },
                          )}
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
                        {getScoreDisplay(row.risk?.score, t)}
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
                          {getTierLabel(tier, t)}
                        </span>
                      </td>

                      <td style={tableCellStyle}>
                        {row.on_time_delivery_percent == null
                          ? t("supplierScorecard.notTracked")
                          : formatPercentage(row.on_time_delivery_percent / 100)}
                      </td>

                      <td style={tableCellStyle}>
                        {incidentCount == null ? t("supplierScorecard.unavailable") : incidentCount}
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
                            {t("supplierScorecard.topRiskReasons")}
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
                              {row.risk_error
                                ? translateApiError(
                                    new Error(row.risk_error),
                                    t,
                                    "supplierScorecard.noRiskReasons",
                                  )
                                : t("supplierScorecard.noRiskReasons")}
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
              {t("supplierScorecard.pagination", {
                page: validPage,
                totalPages,
                count: sortedRows.length,
              })}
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
                {t("supplierScorecard.previous")}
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
                {t("supplierScorecard.next")}
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
