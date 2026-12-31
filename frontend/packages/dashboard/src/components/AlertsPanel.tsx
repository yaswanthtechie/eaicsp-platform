import { Card, CardContent, CardTitle, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Dialog } from "@base-ui/react/dialog";
import {
  ShieldAlert,
  AlertTriangle,
  Info,
  CheckCircle2,
  X,
} from "lucide-react";
import { formatProductLabel, formatWarehouseLabel } from "../api/inventory";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import i18n from "../i18n";
import { List, type RowComponentProps } from "react-window";
import { colors, radius, space } from "../tokens";
import type { AlertMessage } from "../types/forecast";
import Skeleton from "./Skeleton";
import { visuallyHidden } from "./visuallyHidden";
import {
  ALERT_ANNOUNCE_CLEAR_MS,
  ALERT_ANNOUNCE_THROTTLE_MS,
} from "../config/alerts";
import { parseAlertUrlState, updateAlertUrl } from "../utils/dashboardUrlState";
import {
  formatDateTime,
  formatTime,
  formatNumber,
  formatExactNumber,
} from "../utils/formatting";

interface AlertsPanelProps {
  alerts: AlertMessage[];
  connected: boolean;
  isConnecting: boolean;
  failed: boolean;
  onRemove: (id: string) => void;
  onRetry?: () => void;
  productNames?: Record<string, string>;
  warehouseNames?: Record<string, string>;
}

// Payload fields defined by the six supported WebSocket event types.
const EVENT_PAYLOAD_FIELDS: Record<string, string[]> = {
  "inventory.stock.low": [
    "sku_id",
    "warehouse_id",
    "quantity_on_hand",
    "reorder_point",
    "safety_stock",
    "avg_daily_demand",
  ],

  "iot.anomaly.detected": [
    "episode_id",
    "sensor_id",
    "warehouse_id",
    "severity",
    "message",
    "window_start",
    "window_end",
    "first_flag_time",
    "confirmed_time",
    "peak_time",
    "peak_score",
    "threshold",
    "n_flagged",
    "severe",
    "closed_by",
    "top_features",
    "model_version",
  ],

  "supplierrisk.score.changed": [
    "supplier",
    "supplier_id",
    "previous_tier",
    "new_tier",
    "risk_score",
    "supporting_articles",
    "evidence_count",
    "explanation",
  ],

  "eta.shipment.predicted": [
    "shipment_id",
    "po_number",
    "eta_days",
    "confidence_low",
    "confidence_high",
    "model_version",
    "predicted_at",
    "top_features",
  ],

  "forecast.batch.completed": [
    "run_id",
    "model_version",
    "granularity",
    "sku_count",
    "warehouse_count",
    "horizon",
    "completed_at",
    "status",
    "metrics",
    "duration_seconds",
    "destination_mart",
    "message",
  ],

  "data.pipeline.completed": [
    "run_id",
    "status",
    "batches_seen",
    "rows_inserted",
    "rows_updated",
    "rows_rejected",
    "task_states",
    "duration_seconds",
    "pipeline_name",
    "message",
  ],
};

function formatFieldLabel(key: string): string {
  const fallback = key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());

  return i18n.t(`alerts.payloadFields.${key}`, {
    defaultValue: fallback,
  });
}

function formatFieldValue(key: string, value: unknown): string {
  if (value === undefined || value === null || value === "") {
    return i18n.t("common.notAvailable");
  }

  if (typeof value === "object") {
    return JSON.stringify(value, null, 2) ?? i18n.t("common.notAvailable");
  }

  if (typeof value === "number" && Number.isFinite(value)) {
    return key.endsWith("_id") ? String(value) : formatExactNumber(value);
  }

  return String(value);
}

function translateAlertValue(
  value: string,
  category: "tier" | "status" | "forecastStatus",
): string {
  const normalized = value
    .trim()
    .toLowerCase()
    .replace(/[_\s-]+([a-z0-9])/g, (_, character: string) =>
      character.toUpperCase(),
    );

  const keys =
    category === "tier"
      ? [`supplierScorecard.tiers.${normalized}`]
      : category === "forecastStatus"
        ? [`alerts.forecastStatus.${normalized}`]
        : [
            `shipmentStatus.${normalized}`,
            `alerts.severity.${normalized}`,
          ];

  for (const key of keys) {
    if (!i18n.exists(key)) {
      continue;
    }

    return i18n.t(key);
  }

  return value;
}

function formatAlertMessage(
  alert: AlertMessage,
  productNames: Record<string, string>,
  warehouseNames: Record<string, string>,
): string {
  const payload = alert.payload ?? {};

  const getText = (
    key: string,
    fallback = i18n.t("common.notAvailable"),
  ): string => {
    const value = payload[key];

    if (
      (typeof value === "string" && value.length > 0) ||
      (typeof value === "number" && Number.isFinite(value))
    ) {
      return String(value);
    }

    return fallback;
  };

  const getNumeric = (key: string): number | undefined => {
    const value = payload[key];
    return typeof value === "number" && Number.isFinite(value)
      ? value
      : undefined;
  };

  const sku = getText("sku_id");
  const warehouse = getText("warehouse_id");

  const values = {
    sku: productNames[sku] ?? formatProductLabel(sku, productNames),
    warehouse:
      warehouseNames[warehouse] ??
      formatWarehouseLabel(warehouse, warehouseNames),
    quantity: getNumeric("quantity_on_hand"),
    reorderPoint: getNumeric("reorder_point"),
    supplier: getText("supplier"),
    newTier: translateAlertValue(getText("new_tier"), "tier"),
    shipmentId: getText("shipment_id"),
    etaDays: getNumeric("eta_days"),
    runId: getText("run_id"),
    status: translateAlertValue(getText("status"), "status"),
    forecastStatus: translateAlertValue(getText("status"), "forecastStatus"),
  };

  const translations: Record<string, () => string> = {
    "inventory.stock.low": () =>
      i18n.t(
        values.reorderPoint === undefined
          ? "alerts.messages.lowStock"
          : "alerts.messages.lowStockWithReorderPoint",
        {
          ...values,
          quantity:
            values.quantity === undefined
              ? i18n.t("common.notAvailable")
              : formatNumber(values.quantity),
          reorderPoint:
            values.reorderPoint === undefined
              ? undefined
              : formatNumber(values.reorderPoint),
        },
      ),

    "iot.anomaly.detected": () =>
      i18n.t("alerts.messages.coldChainAnomaly", {
        warehouse: values.warehouse,
      }),

    "supplierrisk.score.changed": () =>
      i18n.t("alerts.messages.supplierRiskChange", {
        supplier: values.supplier,
        newTier: values.newTier,
      }),

    "eta.shipment.predicted": () =>
      i18n.t(
        values.etaDays === undefined
          ? "alerts.messages.shipmentEta"
          : "alerts.messages.shipmentEtaWithDays",
        {
          shipmentId: values.shipmentId,
          etaDays: values.etaDays,
        },
      ),

    "forecast.batch.completed": () =>
      i18n.t("alerts.messages.forecastBatchCompleted", {
        runId: values.runId,
        status: values.forecastStatus,
      }),

    "data.pipeline.completed": () =>
      i18n.t("alerts.messages.dataPipelineCompleted", {
        runId: values.runId,
        status: values.status,
      }),
  };

  const translate = translations[alert.eventType ?? ""];

  if (translate) {
    const translatedMessage = translate();

    const producerDetails = [payload.message, payload.explanation]
      .filter(
        (detail): detail is string =>
          typeof detail === "string" && detail.trim().length > 0,
      )
      .map((detail) => {
        let formattedDetail = detail.trim();

        if (typeof payload.sku_id === "string" && payload.sku_id.length > 0) {
          formattedDetail = formattedDetail.replaceAll(
            payload.sku_id,
            values.sku,
          );
        }

        if (
          typeof payload.warehouse_id === "string" &&
          payload.warehouse_id.length > 0
        ) {
          formattedDetail = formattedDetail.replaceAll(
            payload.warehouse_id,
            values.warehouse,
          );
        }

        return formattedDetail;
      })
      .filter((detail, index, details) => details.indexOf(detail) === index);

    const uniqueDetails = producerDetails.filter(
      (detail) =>
        detail !== translatedMessage && !translatedMessage.includes(detail),
    );

    if (uniqueDetails.length === 0) {
      return translatedMessage;
    }

    return `${translatedMessage} — ${uniqueDetails.join(" | ")}`;
  }

  if (
    alert.eventType &&
    !Object.prototype.hasOwnProperty.call(
      EVENT_PAYLOAD_FIELDS,
      alert.eventType,
    )
  ) {
    return i18n.t("alerts.messages.unrecognisedEvent", {
      eventType: alert.eventType,
    });
  }

  let message = alert.message;

  if (typeof payload.sku_id === "string" && productNames[payload.sku_id]) {
    message = message.replaceAll(
      payload.sku_id,
      formatProductLabel(payload.sku_id, productNames),
    );
  }

  if (
    typeof payload.warehouse_id === "string" &&
    warehouseNames[payload.warehouse_id]
  ) {
    message = message.replaceAll(
      payload.warehouse_id,
      formatWarehouseLabel(payload.warehouse_id, warehouseNames),
    );
  }

  return message;
}

function getTitle(alert: AlertMessage): string {
  if (
    alert.eventType &&
    !Object.prototype.hasOwnProperty.call(
      EVENT_PAYLOAD_FIELDS,
      alert.eventType,
    )
  ) {
    return i18n.t("alerts.titles.unrecognisedEvent");
  }
  
  const titleKeys: Record<string, string> = {
    "low-stock": "alerts.titles.lowStock",
    "forecast-change": "alerts.titles.forecastChange",
    "cold-chain-anomaly": "alerts.titles.coldChainAnomaly",
    "supplier-risk-change": "alerts.titles.supplierRiskChange",
    "shipment-eta-update": "alerts.titles.shipmentEtaUpdate",
    "forecast-batch-completed": "alerts.titles.forecastBatchCompleted",
    "data-pipeline-completed": "alerts.titles.dataPipelineCompleted",
    system: "alerts.titles.systemStatus",
  };

  const titleKey = titleKeys[alert.type];

  return titleKey
    ? i18n.t(titleKey)
    : alert.title || i18n.t("alerts.titles.systemStatus");
}

function normalizeSeverity(
  severity: AlertMessage["severity"],
): "critical" | "warning" | "info" | "success" {
  if (
    severity === "critical" ||
    severity === "warning" ||
    severity === "info" ||
    severity === "success"
  ) {
    return severity;
  }

  return "info";
}

function getAlertSeverityBadge(severity: AlertMessage["severity"]) {
  switch (normalizeSeverity(severity)) {
    case "critical":
      return {
        label: i18n.t("alerts.severity.critical"),
        icon: ShieldAlert,
        color: colors.danger,
      };
    case "warning":
      return {
        label: i18n.t("alerts.severity.warning"),
        icon: AlertTriangle,
        color: colors.warning,
      };
    case "success":
      return {
        label: i18n.t("alerts.severity.success"),
        icon: CheckCircle2,
        color: colors.success,
      };
    default:
      return {
        label: i18n.t("alerts.severity.info"),
        icon: Info,
        color: colors.info,
      };
  }
}

function AlertPayloadDetails({
  alert,
  productNames,
  warehouseNames,
}: {
  alert: AlertMessage;
  productNames: Record<string, string>;
  warehouseNames: Record<string, string>;
}) {
  const { t } = useTranslation();

  const eventType = alert.eventType ?? "";
  const payload = alert.payload ?? {};

  const fields = EVENT_PAYLOAD_FIELDS[eventType];

  // Known event: display all contract fields.
  // Unknown event: display whatever payload keys are available.
  const displayedFields: [string, unknown][] = fields
    ? fields.map((key): [string, unknown] => [key, payload[key]])
    : Object.entries(payload);

  if (displayedFields.length === 0) {
    return (
      <p style={{ color: colors.textMuted }}>{t("alerts.noEventDetails")}</p>
    );
  }

  return (
    <div style={{ display: "grid", gap: space.sm }}>
      {displayedFields.map(([key, value]) => (
        <div
          key={key}
          style={{
            padding: space.sm,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.sm,
            background: colors.bg,
          }}
        >
          <p
            style={{
              color: colors.textMuted,
              fontSize: "12px",
              margin: 0,
              marginBottom: space.xs,
            }}
          >
            {formatFieldLabel(key)}
          </p>

          <pre
            style={{
              color: colors.text,
              fontSize: "13px",
              whiteSpace: "pre-wrap",
              overflowWrap: "anywhere",
              margin: 0,
              fontFamily: "inherit",
            }}
          >
            {key === "sku_id" && typeof value === "string"
              ? formatProductLabel(value, productNames)
              : key === "warehouse_id" && typeof value === "string"
                ? formatWarehouseLabel(value, warehouseNames)
                : formatFieldValue(key, value)}
          </pre>
        </div>
      ))}
    </div>
  );
}

const EMPTY_NAMES: Record<string, string> = {};

interface AlertAnnouncerProps {
  alerts: AlertMessage[];
  productNames?: Record<string, string>;
  warehouseNames?: Record<string, string>;
}

// Always mounted, so both live regions exist before any text is written to
// them. Screen readers skip text in a region that is inserted already filled.
function AlertAnnouncer({
  alerts,
  productNames = EMPTY_NAMES,
  warehouseNames = EMPTY_NAMES,
}: AlertAnnouncerProps) {
  const { t } = useTranslation();
  const [criticalText, setCriticalText] = useState("");
  const [politeText, setPoliteText] = useState("");
  const seenIds = useRef(new Set(alerts.map((alert) => alert.id)));
  const pendingPoliteCount = useRef(0);
  const pendingPoliteLatest = useRef<AlertMessage | null>(null);
  const politeScheduled = useRef(false);
  const lastPoliteAt = useRef(Number.NEGATIVE_INFINITY);
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());
  const names = useRef({ productNames, warehouseNames });

  useEffect(() => {
    names.current = { productNames, warehouseNames };
  }, [productNames, warehouseNames]);

  useEffect(() => {
    const pending = timers.current;

    return () => {
      pending.forEach(clearTimeout);
      pending.clear();
    };
  }, []);

  useEffect(() => {
    // The newest alert is first in the list; announce the oldest first.
    if (alerts.length === 0) return;

    let criticalCount = 0;
    let criticalLatest: AlertMessage | null = null;
    let politeCount = 0;
    let politeLatest: AlertMessage | null = null;

    const processAlert = (alert: AlertMessage) => {
      const severity = normalizeSeverity(alert.severity);

      if (severity === "critical") {
        criticalCount++;
        criticalLatest = alert;
      } else if (severity === "warning" || severity === "info") {
        politeCount++;
        politeLatest = alert;
      }
    };

    // Walk oldest to newest and announce every alert not seen before.
    for (let i = alerts.length - 1; i >= 0; i--) {
      if (!seenIds.current.has(alerts[i].id)) {
        processAlert(alerts[i]);
      }
    }

    seenIds.current = new Set(alerts.map((alert) => alert.id));

    if (criticalCount === 0 && politeCount === 0) return;

    const later = (run: () => void, ms: number) => {
      const timer = setTimeout(() => {
        timers.current.delete(timer);
        run();
      }, ms);

      timers.current.add(timer);
    };

    const describe = (alert: AlertMessage) =>
      t("alerts.announcement", {
        severity: t(`alerts.severity.${normalizeSeverity(alert.severity)}`),
        title: getTitle(alert),
        message: formatAlertMessage(
          alert,
          names.current.productNames,
          names.current.warehouseNames,
        ),
      });

    const summarize = (count: number, latest: AlertMessage) =>
      count === 1
        ? describe(latest)
        : t("alerts.newAlertsSummary", {
            count: formatNumber(count),
            latest: describe(latest),
          });

    // Clear first, then write, so identical text is still a change that gets read.
    const announce = (setText: (text: string) => void, text: string) => {
      later(() => setText(""), 0);
      later(() => setText(text), ALERT_ANNOUNCE_CLEAR_MS);
    };

    if (criticalCount > 0 && criticalLatest) {
      announce(setCriticalText, summarize(criticalCount, criticalLatest));
    }

    if (politeCount > 0 && politeLatest) {
      pendingPoliteCount.current += politeCount;
      pendingPoliteLatest.current = politeLatest;
    }

    if (pendingPoliteCount.current === 0 || politeScheduled.current) {
      return;
    }

    // One summary per throttle window: nothing is dropped and nothing piles up.
    const flush = () => {
      politeScheduled.current = false;

      const count = pendingPoliteCount.current;
      const latest = pendingPoliteLatest.current;

      pendingPoliteCount.current = 0;
      pendingPoliteLatest.current = null;

      if (latest) {
        lastPoliteAt.current = Date.now();
        announce(setPoliteText, summarize(count, latest));
      }
    };

    const wait = lastPoliteAt.current + ALERT_ANNOUNCE_THROTTLE_MS - Date.now();

    if (wait <= 0) {
      flush();
    } else {
      politeScheduled.current = true;
      later(flush, wait);
    }
  }, [alerts, t]);

  return (
    <>
      <div aria-live="polite" aria-atomic="true" style={visuallyHidden}>
        {politeText}
      </div>

      <div aria-live="assertive" aria-atomic="true" style={visuallyHidden}>
        {criticalText}
      </div>
    </>
  );
}

interface AlertRowProps {
  items: AlertMessage[];
  productNames: Record<string, string>;
  warehouseNames: Record<string, string>;
  fadingAlertIds: Set<string>;
  onOpen: (alert: AlertMessage, trigger: HTMLElement) => void;
}

function AlertRow({
  ariaAttributes,
  index,
  style,
  items,
  productNames,
  warehouseNames,
  fadingAlertIds,
  onOpen,
}: RowComponentProps<AlertRowProps>) {
  const { t } = useTranslation();
  const alert = items[index];
  const isFading = fadingAlertIds.has(alert.id);

  const severityBadge = getAlertSeverityBadge(alert.severity);
  const SeverityIcon = severityBadge.icon;

  const displayMessage = formatAlertMessage(
    alert,
    productNames,
    warehouseNames,
  );

  return (
    <div
      {...ariaAttributes}
      style={{
        ...style,
        boxSizing: "border-box",
        paddingBottom: space.sm,
        opacity: isFading ? 0 : 1,
        transition: "opacity 0.5s ease",
        pointerEvents: isFading ? "none" : "auto",
      }}
    >
      <div
        style={{
          height: "100%",
          boxSizing: "border-box",
          overflow: "hidden",
          padding: space.md,
          borderRadius: radius.md,
          borderLeft: `4px solid ${severityBadge.color}`,
          background: colors.bg,
        }}
      >
        <h3
          style={{
            margin: 0,
            color: colors.text,
            fontSize: "15px",
          }}
        >
          {getTitle(alert)}
        </h3>

        <button
          type="button"
          tabIndex={isFading ? -1 : 0}
          aria-haspopup="dialog"
          aria-label={t("alerts.viewDetailsAria", {
            title: getTitle(alert),
            message: displayMessage,
          })}
          onClick={(event) => onOpen(alert, event.currentTarget)}
          style={{
            display: "block",
            width: "100%",
            padding: 0,
            border: "none",
            background: "transparent",
            color: colors.text,
            textAlign: "left",
            cursor: "pointer",
          }}
        >
          <div
            style={{
              display: "flex",
              justifyContent: "flex-end",
              marginBottom: space.xs,
            }}
          >
            <Badge
              className="px-3 py-1.5 text-base font-semibold"
              style={{
                color: severityBadge.color,
                backgroundColor: colors.surface,
                borderColor: severityBadge.color,
              }}
            >
              <SeverityIcon size={20} />
              {severityBadge.label}
            </Badge>
          </div>

          <p
            style={{
              margin: 0,
              color: colors.textMuted,
              fontSize: "14px",
              lineHeight: 1.5,
              display: "-webkit-box",
              WebkitBoxOrient: "vertical",
              WebkitLineClamp: 2,
              overflow: "hidden",
            }}
          >
            {displayMessage}
          </p>

          <span
            style={{
              display: "block",
              marginTop: space.xs,
              color: colors.textMuted,
              fontSize: "12px",
            }}
          >
            {formatTime(alert.timestamp)}
          </span>
        </button>
      </div>
    </div>
  );
}

function AlertsPanelBody({
  alerts,
  connected,
  isConnecting,
  failed,
  onRemove,
  onRetry,
  productNames = EMPTY_NAMES,
  warehouseNames = EMPTY_NAMES,
}: AlertsPanelProps) {
  const { t } = useTranslation();

  const [severityFilter, setSeverityFilter] = useState<
    "all" | "critical" | "warning" | "info"
  >(() => parseAlertUrlState(window.location.search).alertSeverity);

  const [selectedAlertId, setSelectedAlertId] = useState(
    () => parseAlertUrlState(window.location.search).alert,
  );

  const selectedAlert =
    alerts.find((alert) => alert.id === selectedAlertId) ?? null;

  const hasUnknownAlert = selectedAlertId !== "" && selectedAlert === null;

  useEffect(() => {
    const handlePopState = () => {
      const urlState = parseAlertUrlState(window.location.search);
      setSelectedAlertId(urlState.alert);
      setSeverityFilter(urlState.alertSeverity);
    };

    window.addEventListener("popstate", handlePopState);

    return () => {
      window.removeEventListener("popstate", handlePopState);
    };
  }, []);
  const alertTriggerRef = useRef<HTMLElement | null>(null);
  const alertListContainerRef = useRef<HTMLDivElement | null>(null);

  const [visibleAlertIds, setVisibleAlertIds] = useState<string[]>([]);
  const [fadingAlertIds, setFadingAlertIds] = useState<Set<string>>(
    () => new Set(),
  );

  const dismissalTimersRef = useRef(
    new Map<string, { fade: number; remove: number }>(),
  );

  const filteredAlerts = useMemo(() => {
    if (severityFilter !== "all") {
      return alerts.filter(
        (alert) => normalizeSeverity(alert.severity) === severityFilter,
      );
    }

    const grouped: Record<
      "critical" | "warning" | "info" | "success",
      AlertMessage[]
    > = {
      critical: [],
      warning: [],
      info: [],
      success: [],
    };

    for (const alert of alerts) {
      grouped[normalizeSeverity(alert.severity)].push(alert);
    }

    return [
      ...grouped.critical,
      ...grouped.warning,
      ...grouped.info,
      ...grouped.success,
    ];
  }, [alerts, severityFilter]);

  const handleRowsRendered = useCallback(
    (visibleRows: { startIndex: number; stopIndex: number }) => {
      const nextVisibleIds =
        visibleRows.stopIndex < visibleRows.startIndex
          ? []
          : filteredAlerts
              .slice(
                visibleRows.startIndex,
                Math.min(visibleRows.stopIndex + 1, visibleRows.startIndex + 2),
              )
              .map((alert) => alert.id);

      setVisibleAlertIds((current) => {
        if (
          current.length === nextVisibleIds.length &&
          current.every((id, index) => id === nextVisibleIds[index])
        ) {
          return current;
        }

        return nextVisibleIds;
      });
    },
    [filteredAlerts],
  );

  useEffect(() => {
    const activeIds = new Set(
      visibleAlertIds.filter((id) => id !== selectedAlert?.id),
    );

    for (const [id, timers] of dismissalTimersRef.current) {
      if (!activeIds.has(id)) {
        window.clearTimeout(timers.fade);
        window.clearTimeout(timers.remove);
        dismissalTimersRef.current.delete(id);

        setFadingAlertIds((current) => {
          if (!current.has(id)) return current;

          const next = new Set(current);
          next.delete(id);
          return next;
        });
      }
    }

    for (const id of activeIds) {
      if (dismissalTimersRef.current.has(id)) continue;

      const fade = window.setTimeout(() => {
        setFadingAlertIds((current) => {
          const next = new Set(current);
          next.add(id);
          return next;
        });
      }, 5000);

      const remove = window.setTimeout(() => {
        dismissalTimersRef.current.delete(id);

        setFadingAlertIds((current) => {
          const next = new Set(current);
          next.delete(id);
          return next;
        });

        onRemove(id);
      }, 5500);

      dismissalTimersRef.current.set(id, { fade, remove });
    }
  }, [visibleAlertIds, selectedAlert?.id, onRemove]);

  useEffect(() => {
    const timersMap = dismissalTimersRef.current;

    return () => {
      timersMap.forEach((timer) => {
        window.clearTimeout(timer.fade);
        window.clearTimeout(timer.remove);
      });

      timersMap.clear();
    };
  }, []);

  const openAlert = useCallback((alert: AlertMessage, trigger: HTMLElement) => {
    alertTriggerRef.current = trigger;
    setSelectedAlertId(alert.id);
    updateAlertUrl({ alert: alert.id });
  }, []);

  const closeAlert = useCallback(() => {
    setSelectedAlertId("");
    updateAlertUrl({ alert: "" }, "replace");

    requestAnimationFrame(() => {
      if (alertTriggerRef.current?.isConnected) {
        alertTriggerRef.current?.focus();
      } else {
        alertListContainerRef.current?.focus();
      }
    });
  }, []);

  const selectedBadge = getAlertSeverityBadge(
    selectedAlert?.severity ?? "info",
  );

  const filterOptions = [
    { value: "all", label: t("alerts.filters.all") },
    { value: "critical", label: t("alerts.severity.critical") },
    { value: "warning", label: t("alerts.severity.warning") },
    { value: "info", label: t("alerts.severity.info") },
  ] as const;

  return (
    <>
      {/* Show paused status in all disconnected states, not just the alerts card. */}
      {!connected && !isConnecting && (
        <p
          role="status"
          aria-live="polite"
          style={{
            color: colors.warning,
            fontSize: 13,
            padding: space.sm,
            margin: 0,
            marginBottom: space.sm,
            background: colors.surface,
            borderRadius: radius.md,
            border: `1px solid ${colors.warning}`,
          }}
        >
          {t("alerts.liveUpdatesPaused")}
        </p>
      )}

      {isConnecting ? (
        <div
          role="status"
          aria-busy="true"
          aria-label={t("alerts.loadingLiveAlerts")}
          style={{
            background: colors.surface,
            padding: space.md,
            borderRadius: radius.md,
          }}
        >
          <Skeleton width="30%" height={28} />

          <div style={{ marginTop: space.md }}>
            <Skeleton width="25%" height={18} />
          </div>

          <div style={{ marginTop: space.md }}>
            <Skeleton width="100%" height={90} borderRadius={radius.md} />
          </div>

          <div style={{ marginTop: space.sm }}>
            <Skeleton width="100%" height={90} borderRadius={radius.md} />
          </div>

          <div style={{ marginTop: space.sm }}>
            <Skeleton width="100%" height={90} borderRadius={radius.md} />
          </div>
        </div>
      ) : failed ? (
        <div
          role="alert"
          style={{
            background: colors.surface,
            padding: space.md,
            borderRadius: radius.md,
            border: `1px solid ${colors.danger}`,
          }}
        >
          <h2
            style={{
              color: colors.text,
              margin: 0,
              marginBottom: space.sm,
            }}
          >
            {t("alerts.connectionErrorTitle")}
          </h2>

          <p
            style={{
              color: colors.textMuted,
              margin: 0,
            }}
          >
            {t("alerts.connectionErrorDescription")}
          </p>

          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              style={{
                marginTop: space.md,
                background: colors.primary,
                color: colors.bg,
                border: "none",
                borderRadius: radius.sm,
                padding: `${space.sm}px ${space.md}px`,
                cursor: "pointer",
              }}
            >
              {t("alerts.retryConnection")}
            </button>
          )}
        </div>
      ) : hasUnknownAlert ? (
        <div
          role="alert"
          style={{
            background: colors.surface,
            padding: space.md,
            borderRadius: radius.md,
            border: `1px solid ${colors.warning}`,
          }}
        >
          <h2 style={{ color: colors.text, margin: 0 }}>
            {t("alerts.alertNotFoundTitle")}
          </h2>
          <p style={{ color: colors.textMuted }}>
            {t("alerts.alertNotFoundDescription")}
          </p>
        </div>
      ) : alerts.length === 0 ? (
        <div
          style={{
            background: colors.surface,
            padding: space.md,
            borderRadius: radius.md,
          }}
        >
          <h2
            style={{
              color: colors.text,
              margin: 0,
            }}
          >
            {t("alerts.noAlerts")}
          </h2>

          {!connected && onRetry && (
            <button
              type="button"
              onClick={onRetry}
              style={{
                marginTop: space.md,
                background: colors.primary,
                color: colors.bg,
                border: "none",
                borderRadius: radius.sm,
                padding: `${space.sm}px ${space.md}px`,
                cursor: "pointer",
              }}
            >
              {t("alerts.retryConnection")}
            </button>
          )}
        </div>
      ) : (
        <Dialog.Root
          open={Boolean(selectedAlert)}
          onOpenChange={(open) => {
            if (!open) {
              closeAlert();
            }
          }}
        >
          <Card aria-label={t("alerts.liveAlerts")}>
            <CardHeader>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: space.sm,
                }}
              >
                <div>
                  <CardTitle>{t("alerts.liveAlerts")}</CardTitle>
                  <p
                    style={{
                      margin: 0,
                      marginTop: space.xs,
                      color: colors.textMuted,
                      fontSize: "12px",
                    }}
                  >
                    {t("alerts.showingAlerts", {
                      visible: formatNumber(filteredAlerts.length),
                      total: formatNumber(alerts.length),
                    })}
                  </p>
                </div>

                <Badge
                  variant={isConnecting ? "secondary" : "outline"}
                  className="border-transparent"
                  style={{
                    background: connected
                      ? colors.successAlpha12
                      : colors.dangerAlpha12,
                    color: connected ? colors.success : colors.dangerText,
                  }}
                >
                  {isConnecting
                    ? t("alerts.connectionStatus.connecting")
                    : connected
                      ? t("alerts.connectionStatus.connected")
                      : t("alerts.connectionStatus.disconnected")}
                </Badge>
              </div>
            </CardHeader>
            <CardContent>
              <div
                style={{
                  display: "flex",
                  gap: space.sm,
                  flexWrap: "wrap",
                  marginBottom: space.md,
                }}
              >
                {filterOptions.map((filter) => (
                  <button
                    key={filter.value}
                    type="button"
                    onClick={() => {
                      setSeverityFilter(filter.value);
                      updateAlertUrl({ alertSeverity: filter.value }, "push");
                    }}
                    aria-pressed={severityFilter === filter.value}
                    style={{
                      padding: `${space.xs}px ${space.md}px`,
                      borderRadius: radius.sm,
                      border: `1px solid ${
                        severityFilter === filter.value
                          ? colors.primary
                          : colors.border
                      }`,
                      background:
                        severityFilter === filter.value
                          ? colors.primary
                          : colors.surface,
                      color:
                        severityFilter === filter.value
                          ? colors.bg
                          : colors.text,
                      cursor: "pointer",
                      fontWeight: 600,
                    }}
                  >
                    {filter.label}
                  </button>
                ))}
              </div>

              {filteredAlerts.length === 0 ? (
                <p style={{ color: colors.textMuted }}>
                  {t("alerts.noFilteredAlerts", {
                    severity:
                      severityFilter === "all"
                        ? ""
                        : `${t(`alerts.severity.${severityFilter}`)} `,
                  })}
                </p>
              ) : (
                <div
                  ref={alertListContainerRef}
                  role="region"
                  aria-label={t("alerts.liveAlertsList")}
                  tabIndex={0}
                  style={{
                    border: `1px solid ${colors.border}`,
                    borderRadius: radius.sm,
                    overflow: "hidden",
                  }}
                >
                  <List
                    role="list"
                    aria-label={t("alerts.liveAlertsList")}
                    rowComponent={AlertRow}
                    rowCount={filteredAlerts.length}
                    rowHeight={156}
                    onRowsRendered={handleRowsRendered}
                    rowKey={(index, rowProps) => rowProps.items[index].id}
                    overscanCount={0}
                    rowProps={{
                      items: filteredAlerts,
                      productNames,
                      warehouseNames,
                      fadingAlertIds,
                      onOpen: openAlert,
                    }}
                    style={{
                      height: Math.min(filteredAlerts.length * 156, 480),
                      width: "100%",
                    }}
                  />
                </div>
              )}
            </CardContent>
          </Card>

          {/* C6: Right-side alert details drawer */}
          <Dialog.Portal>
            <Dialog.Backdrop
              style={{
                position: "fixed",
                inset: 0,
                background: colors.overlayBlack30,
                zIndex: 100,
              }}
            />

            <Dialog.Popup
              style={{
                position: "fixed",
                top: 0,
                right: 0,
                bottom: 0,
                width: "min(520px, 100%)",
                overflowY: "auto",
                padding: space.lg,
                background: colors.surface,
                borderLeft: `1px solid ${colors.border}`,
                color: colors.text,
                zIndex: 101,
                outline: "none",
              }}
            >
              {selectedAlert && (
                <>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: space.md,
                      marginBottom: space.lg,
                    }}
                  >
                    <div>
                      <Dialog.Title
                        style={{
                          fontSize: "20px",
                          fontWeight: 700,
                          margin: 0,
                        }}
                      >
                        {t("alerts.detailsTitle")}
                      </Dialog.Title>

                      <Dialog.Description
                        style={{
                          color: colors.textMuted,
                          fontSize: "13px",
                          marginTop: space.xs,
                        }}
                      >
                        {t("alerts.detailsDescription")}
                      </Dialog.Description>
                    </div>

                    <button
                      type="button"
                      aria-label={t("alerts.closeDetails")}
                      onClick={closeAlert}
                      style={{
                        border: `1px solid ${colors.border}`,
                        borderRadius: radius.sm,
                        background: colors.bg,
                        color: colors.text,
                        padding: space.sm,
                        cursor: "pointer",
                      }}
                    >
                      <X size={20} />
                    </button>
                  </div>

                  <h3 style={{ margin: 0, marginBottom: space.sm }}>
                    {getTitle(selectedAlert)}
                  </h3>

                  <p
                    style={{
                      color: colors.textMuted,
                      lineHeight: 1.5,
                      overflowWrap: "anywhere",
                    }}
                  >
                    {formatAlertMessage(
                      selectedAlert,
                      productNames,
                      warehouseNames,
                    )}
                  </p>

                  <div
                    style={{
                      display: "grid",
                      gap: space.md,
                      marginTop: space.lg,
                      marginBottom: space.lg,
                    }}
                  >
                    <div>
                      <strong>{t("alerts.fields.severity")}</strong>
                      <div style={{ marginTop: space.xs }}>
                        <Badge
                          className="px-3 py-1.5 text-sm font-semibold"
                          style={{
                            color: selectedBadge.color,
                            backgroundColor: colors.surface,
                            borderColor: selectedBadge.color,
                          }}
                        >
                          <selectedBadge.icon size={16} />
                          {selectedBadge.label}
                        </Badge>
                      </div>
                    </div>

                    <div>
                      <strong>{t("alerts.fields.timestamp")}</strong>
                      <p style={{ margin: 0, color: colors.textMuted }}>
                        {formatDateTime(selectedAlert.timestamp)}
                      </p>
                    </div>

                    <div>
                      <strong>{t("alerts.fields.eventType")}</strong>
                      <p style={{ margin: 0, color: colors.textMuted }}>
                        {selectedAlert.eventType || t("common.notAvailable")}
                      </p>
                    </div>

                    <div>
                      <strong>{t("alerts.fields.producer")}</strong>
                      <p style={{ margin: 0, color: colors.textMuted }}>
                        {selectedAlert.producer || t("common.notAvailable")}
                      </p>
                    </div>

                    <div>
                      <strong>{t("alerts.fields.eventVersion")}</strong>
                      <p style={{ margin: 0, color: colors.textMuted }}>
                        {selectedAlert.eventVersion ?? t("common.notAvailable")}
                      </p>
                    </div>

                    <div>
                      <strong>{t("alerts.fields.traceId")}</strong>
                      <p style={{ margin: 0, color: colors.textMuted }}>
                        {selectedAlert.traceId || t("common.notAvailable")}
                      </p>
                    </div>
                  </div>

                  <div
                    style={{
                      borderTop: `1px solid ${colors.border}`,
                      paddingTop: space.md,
                    }}
                  >
                    <h3 style={{ marginTop: 0, marginBottom: space.md }}>
                      {t("alerts.eventPayload")}
                    </h3>

                    <AlertPayloadDetails
                      alert={selectedAlert}
                      productNames={productNames}
                      warehouseNames={warehouseNames}
                    />
                  </div>
                </>
              )}
            </Dialog.Popup>
          </Dialog.Portal>
        </Dialog.Root>
      )}
    </>
  );
}
export default function AlertsPanel(props: AlertsPanelProps) {
  return (
    <>
      <AlertAnnouncer
        alerts={props.alerts}
        productNames={props.productNames}
        warehouseNames={props.warehouseNames}
      />
      <AlertsPanelBody {...props} />
    </>
  );
}
