import { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  formatProductLabel,
  formatWarehouseLabel,
} from "../api/inventory";
import type { InventoryItem } from "../types/forecast";
import { colors, radius, space } from "../tokens";
import { useTranslation } from "react-i18next";
import { formatNumber } from "../utils/formatting";

type HealthStatus = "Healthy" | "Low" | "Critical";
type FilterType = HealthStatus | "Reorder";

function getHealthStatus(daysRemaining: number): HealthStatus {
  if (daysRemaining <= 5) return "Critical";
  if (daysRemaining <= 10) return "Low";
  return "Healthy";
}
interface InventoryHealthProps {
  inventory: InventoryItem[];
  warehouse: string;
  category: string;
  productNames?: Record<string, string>;
  warehouseNames?: Record<string, string>;
}

function InventoryHealth({
  inventory,
  warehouse,
  category,
  productNames = {},
  warehouseNames = {},
}: InventoryHealthProps) {
  const { t } = useTranslation();

  const [activeFilter, setActiveFilter] =
    useState<FilterType | null>(null);

  const filteredInventory = inventory.filter((item) => {
    const warehouseMatches =
      warehouse === "All" ||
      item.warehouse_id === warehouse;

    const categoryMatches =
      category === "All" ||
      item.category === category;

    return warehouseMatches && categoryMatches;
  });

  const healthData = filteredInventory.map((item) => {
    const daysRemaining =
      item.avg_daily_demand > 0
        ? Math.ceil(
            item.quantity_on_hand / item.avg_daily_demand,
          )
        : Infinity;

    return {
      ...item,
      daysRemaining,
      health: getHealthStatus(daysRemaining),
    };
  });

  const healthyCount = healthData.filter(
    (item) => item.health === "Healthy",
  ).length;

  const lowCount = healthData.filter(
    (item) => item.health === "Low",
  ).length;

  const criticalCount = healthData.filter(
    (item) => item.health === "Critical",
  ).length;

  const reorderCount = healthData.filter(
    (item) => item.needs_reorder,
  ).length;

  const filteredItems = activeFilter
    ? healthData.filter((item) =>
        activeFilter === "Reorder"
          ? item.needs_reorder
          : item.health === activeFilter,
      )
    : [];

  const getStatusColor = (status: HealthStatus) => {
    if (status === "Critical") return colors.danger;
    if (status === "Low") return colors.warning;
    return colors.success;
  };

  const handleFilterClick = (filter: FilterType) => {
    setActiveFilter((current) =>
      current === filter ? null : filter,
    );
  };

  const getStatusLabel = (status: HealthStatus) =>
    t(`inventoryHealth.status.${status.toLowerCase()}`);

  const kpis = [
    {
      label: t("inventoryHealth.healthy"),
      value: healthyCount,
      filter: "Healthy" as FilterType,
      color: colors.success,
    },
    {
      label: t("inventoryHealth.lowStock"),
      value: lowCount,
      filter: "Low" as FilterType,
      color: colors.warning,
    },
    {
      label: t("inventoryHealth.critical"),
      value: criticalCount,
      filter: "Critical" as FilterType,
      color: colors.danger,
    },
    {
      label: t("inventoryHealth.needReorder"),
      value: reorderCount,
      filter: "Reorder" as FilterType,
      color: colors.primary,
    },
  ];

  return (
    <Card className="w-full">
      <CardHeader>
        <CardTitle>{t("inventoryHealth.title")}</CardTitle>
          
        <p className="text-sm text-muted-foreground">
          {t("inventoryHealth.description")}
        </p>
      </CardHeader>

      <CardContent>
      <div
        style={{
          display: "grid",
          gridTemplateColumns:
            "repeat(4, minmax(0, 1fr))",
          gap: space.sm,
        }}
      >
        {kpis.map((kpi) => {

          return (
            <Button
              key={kpi.filter}
              type="button"
              variant="outline"
              size="lg"
              onClick={() => handleFilterClick(kpi.filter)}
            >
              <div
                style={{
                  color: colors.textMuted,
                  fontSize: "13px",
                  marginBottom: space.xs,
                }}
              >
                {kpi.label}
              </div>

              <div
                style={{
                  color: kpi.color,
                  fontSize: space.md,
                  fontWeight: 700,
                }}
              >
                {formatNumber(kpi.value)}
              </div>
            </Button>
          );
        })}
      </div>

      {activeFilter && (
        <div
          style={{
            marginTop: space.md,
            borderTop: `1px solid ${colors.border}`,
            paddingTop: space.md,
          }}
        >
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: space.sm,
            }}
          >
            <h3
              style={{
                margin: 0,
                color: colors.text,
                fontSize: "15px",
                fontWeight: 600,
              }}
            >
              {activeFilter === "Reorder"
                ? t("inventoryHealth.itemsNeedingReorder")
                : getStatusLabel(activeFilter)}
            </h3>

            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setActiveFilter(null)}
            >
              {t("common.clear")}
            </Button>
          </div>

          {filteredItems.length === 0 ? (
            <p
              style={{
                color: colors.text,
                fontSize: "13px",
              }}
            >
              {t("inventoryHealth.noItems")}
            </p>
          ) : (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: space.xs,
                maxHeight: "260px",
                overflowY: "auto",
              }}
            >
              {filteredItems.map((item) => (
                <div
                  key={item.sku_id}
                  style={{
                    display: "grid",
                    gridTemplateColumns:
                      "1.5fr 0.8fr 1fr 0.8fr",
                    gap: space.sm,
                    alignItems: "center",
                    padding: `${space.sm}px ${space.md}px`,
                    border: `1px solid ${colors.border}`,
                    borderRadius: radius.sm,
                  }}
                >
                  <div>
                    <div
                      style={{
                        color: colors.text,
                        fontSize: "13px",
                        fontWeight: 600,
                      }}
                    >
                      {formatProductLabel(item.sku_id, productNames, item.product_name)}
                    </div>
                    <div
                      style={{
                        color: colors.textMuted,
                        fontSize: "11px",
                      }}
                    >
                      {item.warehouse_id
                        ? formatWarehouseLabel(item.warehouse_id, warehouseNames)
                        : ""}
                    </div>
                  </div>

                  <div>
                    <div
                      style={{
                        color: colors.textMuted,
                        fontSize: "11px",
                      }}
                    >
                      {t("inventoryHealth.stock")}
                    </div>

                    <div
                      style={{
                        color: colors.text,
                        fontSize: "13px",
                        fontWeight: 600,
                      }}
                    >
                      {formatNumber(item.quantity_on_hand)}
                    </div>
                  </div>

                  <div>
                    <div
                      style={{
                        color: colors.textMuted,
                        fontSize: "11px",
                      }}
                    >
                      {t("inventoryHealth.daysRemaining")}
                    </div>

                    <div
                      style={{
                        color: colors.text,
                        fontSize: "13px",
                        fontWeight: 600,
                      }}
                    >
                      {Number.isFinite(item.daysRemaining)
                        ? `${formatNumber(item.daysRemaining)} ${t("inventoryHealth.days")}`
                        : t("common.notAvailable")}
                    </div>
                  </div>

                  <div style={{ textAlign: "right" }}>
                    <span
                      style={{
                        display: "inline-block",
                        padding: `${space.xs}px ${space.sm}px`,
                        borderRadius: radius.sm,
                        border: `1px solid ${
                          getStatusColor(item.health)
                        }`,
                        color: getStatusColor(item.health),
                        fontSize: "11px",
                        fontWeight: 600,
                      }}
                    >
                      {getStatusLabel(item.health)}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </CardContent>
  </Card>
  );
}

export default InventoryHealth;