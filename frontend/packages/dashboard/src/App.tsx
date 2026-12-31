import {
  lazy,
  memo,
  Profiler,
  startTransition,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ProfilerOnRenderCallback,
} from "react";
import {
  AuthError,
  clearAuthSession,
  getAuthSession,
  getTokenExpiry,
  logout,
  refreshAuthSession,
} from "./api/auth";
import { Link, Routes, Route, Navigate } from "react-router-dom";
import ClientKpiTiles from "./components/ClientKpiTiles";
import { useDashboardData } from "./api/dashboardGraphql";
import Login from "./components/Login";
import { Button } from "@/components/ui/button";
import AlertsPanel from "./components/AlertsPanel";
import DashboardFilters from "./components/DashboardFilters";
import ErrorBoundary from "./components/ErrorBoundary";
import InventoryHealth from "./components/InventoryHealth";
import InventoryHeatmap from "./components/InventoryHeatmap";
import InventoryTable from "./components/InventoryTable";
import NarrativeInsights from "./components/NarrativeInsights";
import ShipmentStatus from "./components/ShipmentStatus";
import SupplierRisk from "./components/SupplierRisk";
import ExportCsvButton from "./components/export/ExportCsvButton";
import ExportPdfButton from "./components/export/ExportPdfButton";
import Skeleton from "./components/Skeleton";
import KpiGrid from "./components/KpiGrid";
import OfflineBanner from "./components/OfflineBanner";
import { mergeAlerts } from "./utils/mergeAlert";
import { mergeIncidents } from "./utils/mergeIncidents";
import type { Incident, IncidentEvent } from "./types/incident";
import AnalyticsKpiPanel from "./components/AnalyticsKpiPanel";
import { fetchInventoryNames, type InventoryNameMaps } from "./api/inventory";
import { useOnlineStatus } from "./hooks/useOnlineStatus";
import { useWebSocket } from "./hooks/useWebSocket";
import { mockUser, type UserRole } from "./mocks/user";
import { colors, radius, space } from "./tokens";
import type {
  AlertMessage,
  InventoryItem,
  WebSocketMessage,
} from "./types/forecast";
import { getKpiSnapshot, saveKpiSnapshot } from "./utils/kpiSnapshot";
import { clearUserData } from "./utils/clearUserData";
import PWAUpdatePrompt from "./components/PWAUpdatePrompt";
import {
  parseDashboardUrlState,
  updateDashboardUrl,
  validateDashboardFilters,
} from "./utils/dashboardUrlState";
import SavedViews from "./components/SavedViews";
import { useTranslation } from "react-i18next";
import {
  getBrowserLanguage,
  getLanguagePreference,
  setLanguagePreference,
  type AppLanguage,
} from "./i18n";

const ForecastChart = lazy(() => import("./components/ForecastChart"));
const ForecastAccuracy = lazy(() => import("./components/ForecastAccuracy"));
const SupplierScorecard = lazy(() => import("./pages/SupplierScorecard"));
const SupplierRiskDistribution = lazy(
  () => import("./components/SupplierRiskDistribution"),
);
const Incidents = lazy(() => import("./pages/Incidents"));

const MemoizedInventoryHealth = memo(InventoryHealth);
const MemoizedInventoryHeatmap = memo(InventoryHeatmap);
const MemoizedInventoryTable = memo(InventoryTable);
const MemoizedNarrativeInsights = memo(NarrativeInsights);
const MemoizedShipmentStatus = memo(ShipmentStatus);
const MemoizedSupplierRisk = memo(SupplierRisk);
const MemoizedKpiGrid = memo(KpiGrid);
const MemoizedDashboardFilters = memo(DashboardFilters);
const MemoizedAnalyticsKpiPanel = memo(AnalyticsKpiPanel);

const USE_MOCK_AUTH = import.meta.env.VITE_USE_MOCK_AUTH === "true";
// Refresh this long before the access token expires.
const REFRESH_BEFORE_EXPIRY_MS = 60_000;
// When the platform is unreachable, retry the refresh this often
// instead of logging the user out.
const REFRESH_RETRY_MS = 15_000;
const handleProfilerRender: ProfilerOnRenderCallback = (
  id,
  phase,
  actualDuration,
  baseDuration,
) => {
  if (
    import.meta.env.DEV &&
    import.meta.env.VITE_ENABLE_PROFILER_LOGS === "true"
  ) {
    console.log(
      `[Profiler] ${id} | ${phase} | actual: ${actualDuration.toFixed(
        2,
      )}ms | base: ${baseDuration.toFixed(2)}ms`,
    );
  }
};

function canAccessSupplierScorecard(role: unknown): boolean {
  return role === "ceo" || role === "warehouse_manager";
}

const canAccessIncidents = canAccessSupplierScorecard;

function mockRoleFromUrl(): string {
  return (
    new URLSearchParams(window.location.search).get("role") ?? mockUser.role
  );
}

function roleFromUrl(): UserRole {
  const urlRole = mockRoleFromUrl();

  return canAccessSupplierScorecard(urlRole)
    ? (urlRole as UserRole)
    : mockUser.role;
}

function buildKpis(
  role: UserRole,
  inventory: InventoryItem[],
  alertCount: number,
) {
  const skus = inventory.length;
  const units = inventory.reduce(
    (total, item) => total + item.quantity_on_hand,
    0,
  );
  const lowStock = inventory.filter((item) => item.needs_reorder).length;

  return role === "warehouse_manager"
    ? [
        { title: "Warehouse SKUs", value: skus },
        { title: "Warehouse Units", value: units },
        { title: "Reorder Items", value: lowStock },
        { title: "Warehouse Alerts", value: alertCount },
      ]
    : [
        { title: "SKUs", value: skus },
        { title: "Total Units", value: units },
        { title: "Low Stock", value: lowStock },
        { title: "Alerts", value: alertCount },
      ];
}
interface DashboardAppProps {
  authRole?: UserRole;
  authUserId?: string;
  onLogout?: () => void;
  alerts: AlertMessage[];
  inventoryUpdates: InventoryItem[];
  connected: boolean;
  isConnecting: boolean;
  failed: boolean;
  onRemoveAlert: (id: string) => void;
  onRetryConnection: () => void;
  inventoryNames: InventoryNameMaps;
}

function DashboardApp({
  authRole,
  authUserId,
  onLogout,
  alerts,
  inventoryUpdates,
  connected,
  isConnecting,
  failed,
  onRemoveAlert,
  onRetryConnection,
  inventoryNames,
}: DashboardAppProps) {
  const { t, i18n } = useTranslation();

  const {
    data: dashboardData,
    loading: dashboardLoading,
    error: dashboardError,
    refetch,
  } = useDashboardData();

  const [role, setRole] = useState<UserRole>(() => authRole ?? roleFromUrl());

  const canViewSupplierScorecard = USE_MOCK_AUTH
    ? canAccessSupplierScorecard(mockRoleFromUrl())
    : canAccessSupplierScorecard(role);
  const isOnline = useOnlineStatus();
  const wasOffline = useRef(false);

  const [initialUrlState] = useState(() =>
  parseDashboardUrlState(window.location.search),
);
  const [filters, setFilters] = useState(initialUrlState.filters);
  const [lowStockOnly, setLowStockOnly] = useState(initialUrlState.lowStockOnly);
  const [selectedKpi, setSelectedKpi] = useState(initialUrlState.selectedKpi);

  const liveInventory = useMemo(() => {
    const updated = [...(dashboardData?.dashboard.inventory ?? [])];

    for (const item of inventoryUpdates) {
      const index = updated.findIndex(
        (existing) => existing.sku_id === item.sku_id,
      );

      if (index === -1) {
        updated.push(item);
      } else {
        updated[index] = item;
      }
    }

    return updated;
  }, [dashboardData?.dashboard.inventory, inventoryUpdates]);

  const inventoryLoaded =
    dashboardData?.dashboard.inventory !== undefined;

  const validatedFilters = useMemo(
    () =>
      validateDashboardFilters(
        filters,
        inventoryLoaded
          ? liveInventory.map((item) => item.warehouse_id)
          : [filters.warehouse],
        inventoryLoaded
          ? liveInventory.map((item) => item.category)
          : [filters.category],
      ),
    [filters, liveInventory, inventoryLoaded],
  );

  const handleFilterChange = useCallback(
    (nextFilters: typeof filters) => {
      const validFilters = validateDashboardFilters(
        nextFilters,
        inventoryLoaded
          ? liveInventory.map((item) => item.warehouse_id)
          : [nextFilters.warehouse],
        inventoryLoaded
          ? liveInventory.map((item) => item.category)
          : [nextFilters.category],
      );

      updateDashboardUrl({ filters: validFilters }, "push");
      setFilters(validFilters);
    },
    [inventoryLoaded, liveInventory],
  );

  useEffect(() => {
    const updateStateFromUrl = () => {
      const urlState = parseDashboardUrlState(window.location.search);
      if (USE_MOCK_AUTH) {
        setRole(roleFromUrl());
      }
      setFilters(urlState.filters);

      setSelectedKpi(urlState.selectedKpi);

      setLowStockOnly(urlState.lowStockOnly);
    };

    window.addEventListener("popstate", updateStateFromUrl);

    return () => {
      window.removeEventListener("popstate", updateStateFromUrl);
    };
  }, []);

  const refreshDashboardData = useCallback(async () => {
    try {
      await refetch();
    } catch {
      // Keep the current data if refresh fails.
    }
  }, [refetch]);

  useEffect(() => {
    if (!isOnline) {
      wasOffline.current = true;
      return;
    }

    if (wasOffline.current) {
      wasOffline.current = false;
      void refreshDashboardData();

      if (!connected && !isConnecting) {
        onRetryConnection();
      }
    }
  }, [
    isOnline,
    connected,
    isConnecting,
    refreshDashboardData,
    onRetryConnection,
  ]);

  const effectiveWarehouse =
    role === "warehouse_manager"
      ? (mockUser.warehouse ?? "")
      : validatedFilters.warehouse;

  const baseFilteredInventory = useMemo(() => {
    return liveInventory.filter((item) => {
      const warehouseMatches =
        effectiveWarehouse === "All" ||
        item.warehouse_id === effectiveWarehouse;

      const categoryMatches =
        validatedFilters.category === "All" || item.category === validatedFilters.category;

      return warehouseMatches && categoryMatches;
    });
  }, [liveInventory, effectiveWarehouse, validatedFilters.category]);

  const filteredInventory = useMemo(() => {
    if (!lowStockOnly) {
      return baseFilteredInventory;
    }

    return baseFilteredInventory.filter((item) => item.needs_reorder);
  }, [baseFilteredInventory, lowStockOnly]);

  const alertCount = alerts.length;

  // KPIs on screen follow the CEO's filters.
  const kpis = useMemo(
    () => buildKpis(role, baseFilteredInventory, alertCount),
    [role, baseFilteredInventory, alertCount],
  );

  // The offline snapshot must hold the role's UNFILTERED totals. Otherwise a
  // CEO who filtered to WH001 would later see WH001 numbers as company totals.
  const roleInventory = useMemo(
    () =>
      role === "warehouse_manager"
        ? liveInventory.filter(
            (item) => item.warehouse_id === effectiveWarehouse,
          )
        : liveInventory,
    [role, liveInventory, effectiveWarehouse],
  );

  const snapshotKpis = useMemo(
    () => buildKpis(role, roleInventory, alertCount),
    [role, roleInventory, alertCount],
  );

  const snapshotScope =
    role === "warehouse_manager" ? `${role}:${effectiveWarehouse}` : role;

  // The saved snapshot is only needed when nothing is in memory
  // (opened while offline, or the first load failed).
  const offlineSnapshot = useMemo(
    () =>
      !dashboardData && (!isOnline || dashboardError)
        ? getKpiSnapshot(snapshotScope)
        : null,
    [dashboardData, isOnline, dashboardError, snapshotScope],
  );

  const staleSince = useMemo(
    () =>
      !isOnline || dashboardError
        ? (getKpiSnapshot(snapshotScope)?.savedAt ?? null)
        : null,
    [isOnline, dashboardError, snapshotScope],
  );

  // Panels only show their own error state when there is nothing to show.
  const panelError = Boolean(dashboardError) && !dashboardData;
  const panelLoading = dashboardLoading && !dashboardData;

  // savedAt = when the data was LOADED, not when a filter last changed.
  const loadedAt = useRef<{ data: unknown; at: string } | null>(null);

  useEffect(() => {
    if (!dashboardData || dashboardError) {
      return;
    }

    if (loadedAt.current?.data !== dashboardData) {
      loadedAt.current = {
        data: dashboardData,
        at: new Date().toISOString(),
      };
    }

    saveKpiSnapshot(snapshotScope, snapshotKpis, loadedAt.current.at);
  }, [dashboardData, dashboardError, snapshotScope, snapshotKpis]);

  const handleKpiClick = useCallback(
    (title: string) => {
      let nextLowStock = lowStockOnly;

      if (title === "Low Stock" || title === "Reorder Items") {
        nextLowStock = !lowStockOnly;
      } else if (
        title === "SKUs" ||
        title === "Total Units" ||
        title === "Warehouse SKUs" ||
        title === "Warehouse Units"
      ) {
        nextLowStock = false;
      }

      updateDashboardUrl(
        {
          selectedKpi: title,
          lowStockOnly: nextLowStock,
        },
        "push",
      );

      setSelectedKpi(title);
      setLowStockOnly(nextLowStock);

      setTimeout(() => {
        if (title === "Alerts") {
          document.getElementById("alerts-section")?.scrollIntoView({
            behavior: "smooth",
          });
        } else {
          document.getElementById("inventory-section")?.scrollIntoView({
            behavior: "smooth",
          });
        }
      }, 0);
    },
    [lowStockOnly],
  );
  const header = (
    <div
      style={{
        background: colors.surface,
        padding: space.md,
        borderRadius: radius.md,
        marginBottom: space.lg,
      }}
    >
      <h1
        style={{
          color: colors.text,
          textAlign: "center",
          margin: 0,
          fontSize: space.xl,
          fontWeight: 700,
        }}
      >
        {t("app.title")}
      </h1>
      <div
        style={{
          display: "flex",
          justifyContent: "center",
          gap: space.md,
          marginTop: space.md,
        }}
      >
        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: space.xs,
            color: colors.text,
          }}
        >
          {t("app.language")}

          <select
            aria-label={t("app.language")}
            value={i18n.language.startsWith("hi") ? "hi" : "en"}
            onChange={(event) => {
              const language = event.target.value as AppLanguage;

              void setLanguagePreference(
                language,
                authUserId,
                USE_MOCK_AUTH,
              );
            }}
            style={{
              padding: space.xs,
              borderRadius: radius.sm,
              background: colors.bg,
              color: colors.text,
              border: `1px solid ${colors.border}`,
              maxWidth: "120px",
            }}
          >
            <option value="en">{t("language.english")}</option>
            <option value="hi">{t("language.hindi")}</option>
          </select>
        </label>
        {canViewSupplierScorecard && (
          <Link
            to="/suppliers"
            style={{
              color: colors.info,
              textDecoration: "none",
              fontWeight: 600,
            }}
          >
            {t("navigation.suppliers")}
          </Link>
        )}
        {canAccessIncidents(
          USE_MOCK_AUTH ? mockRoleFromUrl() : role,
        ) && (
          <Link
            to="/incidents"
            style={{
              color: colors.info,
              textDecoration: "none",
              fontWeight: 600,
            }}
          >
            {t("navigation.incidents")}
          </Link>
        )}
        {onLogout && (
          <Button type="button" onClick={onLogout}>
            {t("app.logout")}
          </Button>
        )}
      </div>
    </div>
  );

  if (!dashboardData && offlineSnapshot) {
    return (
      <div
        style={{
          background: colors.bg,
          minHeight: "100vh",
          padding: space.lg,
          boxSizing: "border-box",
        }}
      >
        {header}

        <OfflineBanner
          savedAt={offlineSnapshot.savedAt}
          isOnline={isOnline}
          hasServerError={Boolean(dashboardError)}
          onRetry={() => void refreshDashboardData()}
        />

        <MemoizedAnalyticsKpiPanel />

        <ClientKpiTiles />

        <KpiGrid
          kpis={offlineSnapshot.kpis}
          selectedKpi={selectedKpi}
          lowStockOnly={lowStockOnly}
          onSelect={handleKpiClick}
        />

        <p
          style={{
            color: colors.textMuted,
            marginTop: space.lg,
          }}
        >
          {t("dashboard.offlineMessage")}
        </p>
      </div>
    );
  }

  if (dashboardLoading && !dashboardData) {
    return (
      <div
        style={{
          background: colors.bg,
          minHeight: "100vh",
          padding: space.lg,
          color: colors.text,
        }}
      >
        {t("app.loading")}
      </div>
    );
  }

  if (dashboardError && !dashboardData) {
    return (
      <div
        role="alert"
        style={{
          background: colors.bg,
          minHeight: "100vh",
          padding: space.lg,
          color: colors.text,
        }}
      >
        <p style={{ margin: 0, marginBottom: space.md }}>
          {t("dashboard.loadError")}
        </p>

        <button
          type="button"
          onClick={() => void refreshDashboardData()}
          style={{
            background: colors.primary,
            color: colors.text,
            border: "none",
            borderRadius: radius.sm,
            padding: `${space.sm}px ${space.md}px`,
            cursor: "pointer",
          }}
        >
          {t("app.retry")}
        </button>
      </div>
    );
  }
  if (role === "warehouse_manager" && !mockUser.warehouse) {
    return (
      <div
        style={{
          background: colors.bg,
          minHeight: "100vh",
          padding: space.lg,
          color: colors.text,
        }}
      >
        {header}

        <p>{t("dashboard.noWarehouse")}</p>
      </div>
    );
  }
  return (
    <div
      style={{
        background: colors.bg,
        minHeight: "100vh",
        padding: space.lg,
        boxSizing: "border-box",
      }}
    >
      {header}

      <MemoizedDashboardFilters
        filters={validatedFilters}
        onFilterChange={handleFilterChange}
        lockedWarehouse={
          role === "warehouse_manager" ? effectiveWarehouse : undefined
        }
        inventory={liveInventory}
        warehouseNames={inventoryNames.warehouses}
      />

      <div
        style={{
          display: "flex",
          gap: space.md,
          alignItems: "center",
          marginBottom: space.lg,
        }}
      >
        <ExportCsvButton
          role={role}
          inventory={filteredInventory}
          productNames={inventoryNames.products}
          warehouseNames={inventoryNames.warehouses}
          suppliers={dashboardData?.dashboard.supplierRisk ?? []}
          shipments={
            dashboardData?.dashboard.shipmentStatus ?? {
              total: 0,
              pending: 0,
              delivered: 0,
              in_transit: 0,
              delayed: 0,
              cancelled: 0,
            }
          }
        />

        <ExportPdfButton
          role={role}
          inventory={filteredInventory}
          productNames={inventoryNames.products}
          warehouseNames={inventoryNames.warehouses}
          suppliers={dashboardData?.dashboard.supplierRisk ?? []}
          shipments={
            dashboardData?.dashboard.shipmentStatus ?? {
              total: 0,
              pending: 0,
              delivered: 0,
              in_transit: 0,
              delayed: 0,
              cancelled: 0,
            }
          }
          filters={{ ...validatedFilters, warehouse: effectiveWarehouse }}
          kpis={kpis}
        />
      </div>
      {staleSince && (
        <OfflineBanner
          savedAt={staleSince}
          isOnline={isOnline}
          hasServerError={Boolean(dashboardError)}
          onRetry={() => void refreshDashboardData()}
        />
      )}
      <MemoizedAnalyticsKpiPanel />

      <ClientKpiTiles />

      <MemoizedKpiGrid
        kpis={kpis}
        selectedKpi={selectedKpi}
        lowStockOnly={lowStockOnly}
        onSelect={handleKpiClick}
      />
      <div
        style={{
          marginTop: space.lg,
          marginBottom: space.lg,
          border: `1px solid ${colors.border}`,
          borderRadius: radius.md,
          color: colors.text,
        }}
      >
        <ErrorBoundary>
          <MemoizedNarrativeInsights
            inventory={baseFilteredInventory}
            warehouseNames={inventoryNames.warehouses}
            suppliers={dashboardData?.dashboard.supplierRisk ?? []}
            shipments={
              dashboardData?.dashboard.shipmentStatus ?? {
                total: 0,
                pending: 0,
                delivered: 0,
                in_transit: 0,
                delayed: 0,
                cancelled: 0,
              }
            }
            showSupplierInsight={role === "ceo"}
          />
        </ErrorBoundary>
      </div>

      {lowStockOnly && (
        <div
          style={{
            background: colors.surface,
            border: `1px solid ${colors.warning}`,
            borderRadius: radius.md,
            padding: space.sm,
            marginBottom: space.lg,
            color: colors.text,
            fontSize: 14,
          }}
        >
          {t("dashboard.lowStockOnly")}
        </div>
      )}

      <div className="dashboard-grid">
        <div className="forecast-section">
          <div
            style={{
              background: colors.surface,
              padding: space.lg,
              borderRadius: radius.lg,
              boxSizing: "border-box",
              width: "100%",
            }}
          >
            <ErrorBoundary>
              <Suspense fallback={<Skeleton />}>
                <Profiler id="ForecastChart" onRender={handleProfilerRender}>
                  <ForecastChart
                    startDate={validatedFilters.startDate}
                    endDate={validatedFilters.endDate}
                    data={dashboardData?.dashboard.forecast ?? []}
                    loading={panelLoading}
                    error={panelError}
                    onRetry={() => void refetch()}
                  />
                </Profiler>
              </Suspense>
            </ErrorBoundary>
          </div>
        </div>

        <div id="alerts-section" className="alerts-section">
          <ErrorBoundary>
            <AlertsPanel
              alerts={alerts}
              connected={connected}
              isConnecting={isConnecting}
              failed={failed}
              onRemove={onRemoveAlert}
              onRetry={onRetryConnection}
              productNames={inventoryNames.products}
              warehouseNames={inventoryNames.warehouses}
            />
          </ErrorBoundary>
        </div>
      </div>

      <div className="kpi-suite-grid">
        <ErrorBoundary>
          <Suspense fallback={<Skeleton />}>
            <ForecastAccuracy
              startDate={validatedFilters.startDate}
              endDate={validatedFilters.endDate}
              data={dashboardData?.dashboard.forecastAccuracy ?? []}
              loading={panelLoading}
              error={panelError}
              onRetry={() => void refetch()}
            />
          </Suspense>
        </ErrorBoundary>

        <ErrorBoundary>
          <MemoizedInventoryHealth
            inventory={liveInventory}
            warehouse={effectiveWarehouse}
            category={validatedFilters.category}
            productNames={inventoryNames.products}
            warehouseNames={inventoryNames.warehouses}
          />
        </ErrorBoundary>

        {role === "ceo" && (
          <ErrorBoundary>
            <MemoizedSupplierRisk
              supplierRisk={dashboardData?.dashboard.supplierRisk ?? []}
              loading={panelLoading}
              error={panelError}
              onRetry={refreshDashboardData}
            />
          </ErrorBoundary>
        )}

        <ErrorBoundary>
          <MemoizedShipmentStatus
            shipmentStatus={dashboardData?.dashboard.shipmentStatus}
            loading={panelLoading}
            error={panelError}
            onRetry={refreshDashboardData}
          />
        </ErrorBoundary>
      </div>

      <div
        id="inventory-section"
        className="inventory-section"
        style={{
          marginTop: space.lg,
          width: "100%",
        }}
      >
        <div
          style={{
            background: colors.surface,
            padding: space.lg,
            borderRadius: radius.lg,
            boxSizing: "border-box",
            width: "100%",
          }}
        >
          <ErrorBoundary>
            <Profiler id="InventoryTable" onRender={handleProfilerRender}>
              <MemoizedInventoryTable
                data={filteredInventory}
                productNames={inventoryNames.products}
                warehouseNames={inventoryNames.warehouses}
              />
            </Profiler>
          </ErrorBoundary>
        </div>

        <div
          style={{
            background: colors.surface,
            padding: space.lg,
            borderRadius: radius.lg,
            boxSizing: "border-box",
            width: "100%",
            marginTop: space.lg,
          }}
        >
          <ErrorBoundary>
            <Profiler id="InventoryHeatmap" onRender={handleProfilerRender}>
              <MemoizedInventoryHeatmap
                data={filteredInventory}
                productNames={inventoryNames.products}
                warehouseNames={inventoryNames.warehouses}
              />
            </Profiler>
          </ErrorBoundary>
        </div>

        {role === "ceo" && (
          <div
            style={{
              background: colors.surface,
              padding: space.lg,
              borderRadius: radius.lg,
              boxSizing: "border-box",
              width: "100%",
              marginTop: space.lg,
            }}
          >
            <ErrorBoundary>
              <Suspense fallback={<Skeleton />}>
                <SupplierRiskDistribution
                  supplierRisk={dashboardData?.dashboard.supplierRisk ?? []}
                  loading={panelLoading}
                  error={panelError}
                  onRetry={() => void refetch()}
                />
              </Suspense>
            </ErrorBoundary>
          </div>
        )}
      </div>
    </div>
  );
}
function App() {
  const { t, i18n } = useTranslation();
  const [authSession, setAuthSession] = useState(getAuthSession);

  const authUserId = authSession?.userId;

  useLayoutEffect(() => {
    const language =
      !USE_MOCK_AUTH && !authUserId
        ? getBrowserLanguage()
        : getLanguagePreference(authUserId, USE_MOCK_AUTH);

    if (i18n.language !== language) {
      void i18n.changeLanguage(language);
    }
  }, [authUserId, i18n]);

  const [incidents, setIncidents] = useState<Incident[]>([]);

  const [inventoryNames, setInventoryNames] = useState<InventoryNameMaps>({
    products: {},
    warehouses: {},
  });
  const handleIncidentEvent = useCallback((event: IncidentEvent) => {
    setIncidents((prev) => mergeIncidents(prev, [event]));
  }, []);

  const [alerts, setAlerts] = useState<AlertMessage[]>([]);
  const [inventoryUpdates, setInventoryUpdates] = useState<InventoryItem[]>([]);

  const latestEtaRef = useRef(new Map<string, number>());
  const pendingAlertsRef = useRef<AlertMessage[]>([]);
  const alertFlushTimerRef = useRef<number | null>(null);

  const resetLiveData = useCallback(() => {
    if (alertFlushTimerRef.current !== null) {
      window.cancelAnimationFrame(alertFlushTimerRef.current);
      alertFlushTimerRef.current = null;
    }
    pendingAlertsRef.current = [];
    latestEtaRef.current.clear();
    setAlerts([]);
    setInventoryUpdates([]);
    setIncidents([]);
  }, []);
  
  const sessionRole = authSession?.role;
  const previousRoleRef = useRef(sessionRole);

  useEffect(() => {
    const previousRole = previousRoleRef.current;
    previousRoleRef.current = sessionRole;

    if (previousRole !== undefined && previousRole !== sessionRole) {
      resetLiveData();
    }
  }, [sessionRole, resetLiveData]);

  const handleMessage = useCallback(
    (data: WebSocketMessage | IncidentEvent) => {
      if ("event_type" in data) {
        handleIncidentEvent(data);
        return;
      }

      if (data.type === "inventory_update") {
        setInventoryUpdates((prev) => {
          const existingIndex = prev.findIndex(
            (item) => item.sku_id === data.item.sku_id,
          );

          if (existingIndex === -1) {
            return [...prev, data.item];
          }

          const updated = [...prev];
          updated[existingIndex] = data.item;

          return updated;
        });

        return;
      }

      if (
        data.type === "shipment-eta-update" &&
        data.shipmentId &&
        data.predictedAt
      ) {
        const predictedAt = Date.parse(data.predictedAt);
        const latest = latestEtaRef.current.get(data.shipmentId);

        if (
          !Number.isFinite(predictedAt) ||
          (latest !== undefined && predictedAt <= latest)
        ) {
          return;
        }

        latestEtaRef.current.set(data.shipmentId, predictedAt);
      }

      pendingAlertsRef.current.push(data);

      if (alertFlushTimerRef.current === null) {
        alertFlushTimerRef.current = window.requestAnimationFrame(() => {
          alertFlushTimerRef.current = null;

          const batch = pendingAlertsRef.current;
          pendingAlertsRef.current = [];

          if (batch.length === 0) return;

          startTransition(() => {
            setAlerts((prev) => mergeAlerts(prev, batch));
          });
        });
      }
    },
    [handleIncidentEvent],
  );

  useEffect(() => {
    return () => {
      if (alertFlushTimerRef.current !== null) {
        window.cancelAnimationFrame(alertFlushTimerRef.current);
      }

      alertFlushTimerRef.current = null;
      pendingAlertsRef.current = [];
    };
  }, []);

  const removeAlert = useCallback((id: string) => {
    setAlerts((prev) => prev.filter((alert) => alert.id !== id));
  }, []);

  useEffect(() => {
    if (!import.meta.env.DEV || import.meta.env.VITE_USE_MOCK_WS !== "true") {
      return;
    }

    let active = true;

    void import("./mocks/wsServer").then((mockModule) => {
      if (!active) return;

      const {
        startMockWebSocketServer,
        pushMockAlert,
        dropMockWebSocketConnections,
      } = mockModule;

      startMockWebSocketServer();

      const mockWindow = window as Window & {
        __pushAlert?: typeof pushMockAlert;
        __dropWebSocket?: typeof dropMockWebSocketConnections;
      };

      mockWindow.__pushAlert = pushMockAlert;
      mockWindow.__dropWebSocket = dropMockWebSocketConnections;
    });

    return () => {
      active = false;

      const mockWindow = window as Window & {
        __pushAlert?: unknown;
        __dropWebSocket?: unknown;
      };

      delete mockWindow.__pushAlert;
      delete mockWindow.__dropWebSocket;
    };
  }, []);

  const wsUrl =
    !USE_MOCK_AUTH && !authSession
      ? ""
      : import.meta.env.VITE_ALERTS_WS_URL ||
        (import.meta.env.DEV && import.meta.env.VITE_USE_MOCK_WS === "true"
          ? "ws://localhost:8080"
          : "");

  const { connected, isConnecting, failed, retryConnection } = useWebSocket({
    url: wsUrl,
    onMessage: handleMessage,
    autoReconnect: true,
    maxRetries: 5,
    requireToken: !USE_MOCK_AUTH,
    onAuthSessionRefreshed: setAuthSession,
  });

  useEffect(() => {
    let cancelled = false;
    let retryTimer: number | undefined;

    const loadNames = (attempt: number) => {
      void fetchInventoryNames().then((names) => {
        if (cancelled) {
          return;
        }

        setInventoryNames(names);

        const nothingFound =
          Object.keys(names.products).length === 0 ||
          Object.keys(names.warehouses).length === 0;

        // Retry once after 30 seconds if Inventory is unavailable.
        if (nothingFound && attempt === 0) {
          retryTimer = window.setTimeout(() => loadNames(1), 30_000);
        }
      });
    };

    loadNames(0);

    return () => {
      cancelled = true;
      window.clearTimeout(retryTimer);
    };
  }, [authSession?.role]);
  const [authErrorKey, setAuthErrorKey] = useState("");
  const lastRefreshAttemptAt = useRef(0);
  const authOperationId = useRef(0);

  useEffect(() => {
    if (USE_MOCK_AUTH || !authSession) {
      return;
    }

    let timer: number | undefined;

    function scheduleRefresh(delayMs: number) {
      const elapsed = Date.now() - lastRefreshAttemptAt.current;
      // Enforce a minimum gap between refresh attempts.
      const minimumWait =
        lastRefreshAttemptAt.current === 0 ? 0 : Math.max(15_000 - elapsed, 0);
      timer = window.setTimeout(
        () => {
          void refreshBeforeExpiry();
        },
        Math.max(delayMs, minimumWait),
      );
    }

    async function refreshBeforeExpiry() {
      const operationId = authOperationId.current;

      lastRefreshAttemptAt.current = Date.now();
      try {
        const refreshedSession = await refreshAuthSession();

        if (operationId !== authOperationId.current) {
          return;
        }

        setAuthSession(refreshedSession);
      } catch (err) {
        if (operationId !== authOperationId.current) {
          return;
        }

        if (err instanceof AuthError && err.kind === "unavailable") {
          scheduleRefresh(REFRESH_RETRY_MS);
          return;
        }
        void clearUserData(authSession?.userId);
        void i18n.changeLanguage(getBrowserLanguage());
        clearAuthSession();
        setAuthSession(null);
        setAuthErrorKey("auth.sessionExpired");
      }
    }

    let delayMs = 0;

    try {
      delayMs =
        getTokenExpiry(authSession.access_token) -
        Date.now() -
        REFRESH_BEFORE_EXPIRY_MS;
    } catch {
      // Refresh after the minimum delay if the expiry cannot be read.
    }

    scheduleRefresh(Math.max(delayMs, 0));

    return () => {
      window.clearTimeout(timer);
    };
  }, [authSession, t, i18n]);

  const handleLogout = async () => {
    const sessionToLogout = authSession;

    authOperationId.current += 1;

    await clearUserData(sessionToLogout?.userId);
    void i18n.changeLanguage(getBrowserLanguage());
    clearAuthSession();
    setAuthSession(null);
    resetLiveData();
    setAuthErrorKey("");

    if (sessionToLogout) {
      try {
        await logout(sessionToLogout);
      } catch {
        // Local logout is already complete.
      }
    }
  };

  if (USE_MOCK_AUTH) {
    return (
      <>
        <PWAUpdatePrompt />
        <SavedViews />
        <Routes>
          <Route
            path="/"
            element={
              <DashboardApp
                alerts={alerts}
                inventoryUpdates={inventoryUpdates}
                connected={connected}
                isConnecting={isConnecting}
                failed={failed}
                onRemoveAlert={removeAlert}
                onRetryConnection={retryConnection}
                inventoryNames={inventoryNames}
              />
            }
          />

          <Route
            path="/incidents"
            element={
              canAccessIncidents(mockRoleFromUrl()) ? (
                <Suspense fallback={<Skeleton />}>
                  <Incidents
                    incidents={incidents}
                    productNames={inventoryNames.products}
                    warehouseNames={inventoryNames.warehouses}
                  />
                </Suspense>
              ) : (
                <Navigate to="/" replace />
              )
            }
          />
          <Route
            path="/suppliers"
            element={
              canAccessSupplierScorecard(mockRoleFromUrl()) ? (
                <Suspense fallback={<Skeleton />}>
                  <SupplierScorecard />
                </Suspense>
              ) : (
                <Navigate to="/" replace />
              )
            }
          />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </>
    );
  }

  if (!authSession) {
    return (
      <Login
        errorMessage={authErrorKey ? t(authErrorKey) : ""}
        onLogin={() => {
          setAuthErrorKey("");
          setAuthSession(getAuthSession());
        }}
      />
    );
  }

  return (
    <>
      <PWAUpdatePrompt />
      <SavedViews />
      <Routes>
        <Route
          path="/"
          element={
            <DashboardApp
              // Remount if a refreshed token carries a different role.
              key={authSession.role}
              authRole={authSession.role}
              authUserId={authSession.userId}
              onLogout={handleLogout}
              alerts={alerts}
              inventoryUpdates={inventoryUpdates}
              connected={connected}
              isConnecting={isConnecting}
              failed={failed}
              onRemoveAlert={removeAlert}
              onRetryConnection={retryConnection}
              inventoryNames={inventoryNames}
            />
          }
        />

        <Route
          path="/incidents"
          element={
            canAccessIncidents(authSession.role) ? (
              <Suspense fallback={<Skeleton />}>
                <Incidents
                  incidents={incidents}
                  productNames={inventoryNames.products}
                  warehouseNames={inventoryNames.warehouses}
                />
              </Suspense>
            ) : (
              <Navigate to="/" replace />
            )
          }
        />
        <Route
          path="/suppliers"
          element={
            canAccessSupplierScorecard(authSession.role) ? (
              <Suspense fallback={<Skeleton />}>
                <SupplierScorecard
                  onAuthSessionRefreshed={setAuthSession}
                  onLogout={handleLogout}
                />
              </Suspense>
            ) : (
              <Navigate to="/" replace />
            )
          }
        />

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
}

export default App;
