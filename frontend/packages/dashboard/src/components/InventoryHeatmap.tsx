import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatProductLabel, formatWarehouseLabel } from "../api/inventory";
import {
  memo,
  useCallback,
  useMemo,
  useState,
  type KeyboardEvent,
} from "react";
import { useTranslation } from "react-i18next";
import { List, type RowComponentProps } from "react-window";
import { colors, radius, space } from "../tokens";
import type { InventoryItem } from "../types/forecast";
import { formatNumber } from "../utils/formatting";
import Skeleton from "./Skeleton";

interface InventoryHeatmapProps {
  data: InventoryItem[];
  loading?: boolean;
  error?: boolean;
  onRetry?: () => void;
  productNames?: Record<string, string>;
  warehouseNames?: Record<string, string>;
}

interface CategorySummary {
  category: string;
  quantity: number;
  reorderPoint: number;
  status: string;
  items: InventoryItem[];
}

interface InventoryItemRowProps {
  items: InventoryItem[];
  getStatusColor: (status: string) => string;
  getStatus: (quantity: number, reorderPoint: number) => string;
  hovered: string | null;
  setHovered: (sku: string | null) => void;
  productNames: Record<string, string>;
}

function InventoryItemRow({
  index,
  style,
  items,
  getStatusColor,
  getStatus,
  hovered,
  setHovered,
  productNames,
}: RowComponentProps<InventoryItemRowProps>) {
  const { t } = useTranslation();

  const item = items[index];

  if (!item) {
    return null;
  }

  const itemStatus = getStatus(item.quantity_on_hand, item.reorder_point);

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      setHovered(item.sku_id);
    }

    if (event.key === "Escape") {
      event.preventDefault();
      setHovered(null);
    }
  };

  return (
    <div
      style={{
        ...style,
        padding: `0 ${space.xs}px`,
        boxSizing: "border-box",
      }}
      role="listitem"
      onMouseEnter={() => setHovered(item.sku_id)}
      onMouseLeave={() => setHovered(null)}
    >
      <button
        type="button"
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          width: "100%",
          height: "100%",
          padding: 0,
          fontSize: 11,
          color: hovered === item.sku_id ? colors.text : colors.textMuted,
          background: hovered === item.sku_id ? colors.surface : "transparent",
          border: "none",
          borderRadius: radius.sm,
          cursor: "pointer",
          boxSizing: "border-box",
          textAlign: "left",
          outlineOffset: -2,
        }}
        aria-label={t("inventoryHeatmap.itemAccessibility", {
          product: formatProductLabel(item.sku_id, productNames),
          stock: formatNumber(item.quantity_on_hand),
          reorderPoint: formatNumber(item.reorder_point),
        })}
        onFocus={() => setHovered(item.sku_id)}
        onKeyDown={handleKeyDown}
      >
        <span>{formatProductLabel(item.sku_id, productNames)}</span>

        <span
          style={{
            color: getStatusColor(itemStatus),
            fontWeight: 600,
          }}
        >
          {formatNumber(item.quantity_on_hand)}
        </span>
      </button>
    </div>
  );
}

function InventoryHeatmap({
  data,
  loading = false,
  error = false,
  onRetry,
  productNames = {},
  warehouseNames = {},
}: InventoryHeatmapProps) {
  const { t } = useTranslation();

  const inventoryData = data;

  const [hovered, setHovered] = useState<string | null>(null);

  const getStatus = useCallback((quantity: number, reorderPoint: number) => {
    if (quantity < reorderPoint) {
      return "danger";
    }

    if (quantity < reorderPoint * 1.5) {
      return "warning";
    }

    return "success";
  }, []);

  const getStatusLabel = (quantity: number, reorderPoint: number) => {
    if (quantity < reorderPoint) {
      return t("inventoryHeatmap.status.needsReorder");
    }

    if (quantity < reorderPoint * 1.5) {
      return t("inventoryHeatmap.status.lowSoon");
    }

    return t("inventoryHeatmap.status.healthy");
  };

  const getStatusColor = useCallback((status: string) => {
    if (status === "danger") {
      return colors.danger;
    }

    if (status === "warning") {
      return colors.warning;
    }

    return colors.success;
  }, []);

  const warehouseSummaries = useMemo(() => {
    const warehouseMap = new Map<string, Map<string, InventoryItem[]>>();

    inventoryData.forEach((item) => {
      let categoryMap = warehouseMap.get(item.warehouse_id);

      if (!categoryMap) {
        categoryMap = new Map<string, InventoryItem[]>();
        warehouseMap.set(item.warehouse_id, categoryMap);
      }

      let items = categoryMap.get(item.category);

      if (!items) {
        items = [];
        categoryMap.set(item.category, items);
      }

      items.push(item);
    });

    return Array.from(warehouseMap.entries()).map(
      ([warehouse, categoryMap]) => {
        const categories: CategorySummary[] = Array.from(
          categoryMap.entries(),
        ).map(([category, items]) => {
          const quantity = items.reduce(
            (total, item) => total + item.quantity_on_hand,
            0,
          );

          const reorderPoint = items.reduce(
            (total, item) => total + item.reorder_point,
            0,
          );

          return {
            category,
            quantity,
            reorderPoint,
            status: getStatus(quantity, reorderPoint),
            items,
          };
        });

        return {
          warehouse,
          categories,
        };
      },
    );
  }, [inventoryData, getStatus]);

  if (loading) {
    return (
      <div
        style={{
          background: colors.surface,
          padding: space.md,
          borderRadius: radius.md,
          border: `1px solid ${colors.border}`,
          color: colors.text,
          width: "100%",
          boxSizing: "border-box",
        }}
        aria-busy="true"
        aria-label={t("inventoryHeatmap.loading")}
      >
        <Skeleton width="35%" height={28} />

        <div style={{ marginTop: space.sm }}>
          <Skeleton width="30%" height={16} />
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
            gap: space.md,
            marginTop: space.md,
          }}
        >
          <Skeleton width="100%" height={220} borderRadius={radius.md} />

          <Skeleton width="100%" height={220} borderRadius={radius.md} />

          <Skeleton width="100%" height={220} borderRadius={radius.md} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div
        style={{
          minHeight: 300,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: space.sm,
          color: colors.text,
          background: colors.surface,
          border: `1px solid ${colors.border}`,
          borderRadius: radius.md,
          textAlign: "center",
        }}
        role="alert"
      >
        <h3>{t("inventoryHeatmap.error")}</h3>

        <Button
          variant="destructive"
          onClick={onRetry}
          aria-label={t("inventoryHeatmap.retry")}
        >
          {t("app.retry")}
        </Button>
      </div>
    );
  }

  if (inventoryData.length === 0) {
    return (
      <div
        style={{
          background: colors.surface,
          border: `1px solid ${colors.border}`,
          borderRadius: radius.md,
          padding: space.md,
          color: colors.textMuted,
        }}
        role="status"
      >
        {t("inventoryHeatmap.noData")}
      </div>
    );
  }

  return (
    <Card className="w-full">
      <CardHeader>
        <CardTitle>{t("inventoryHeatmap.title")}</CardTitle>
        <p className="text-sm text-muted-foreground">
          {t("inventoryHeatmap.description")}
        </p>
      </CardHeader>
      <CardContent>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
            gap: space.md,
          }}
        >
          {warehouseSummaries.map(({ warehouse, categories }) => {
            const reorderCount = categories.filter(
              (category) => category.status === "danger",
            ).length;

            return (
              <div
                key={warehouse}
                style={{
                  background: colors.bg,
                  border: `1px solid ${colors.border}`,
                  borderRadius: radius.md,
                  padding: space.md,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: space.sm,
                    marginBottom: space.md,
                  }}
                >
                  <strong
                    style={{
                      fontSize: 16,
                      color: colors.text,
                    }}
                  >
                    {formatWarehouseLabel(warehouse, warehouseNames)}
                  </strong>

                  {reorderCount > 0 ? (
                    <Badge variant="destructive">
                      {t("inventoryHeatmap.reorderCount", {
                        count: formatNumber(reorderCount),
                      })}
                    </Badge>
                  ) : (
                    <Badge variant="secondary">
                      {t("inventoryHeatmap.status.healthy")}
                    </Badge>
                  )}
                </div>
                {categories.map((category) => {
                  const statusColor = getStatusColor(category.status);

                  const percentage =
                    category.reorderPoint > 0
                      ? Math.min(
                          (category.quantity / (category.reorderPoint * 2)) *
                            100,
                          100,
                        )
                      : 100;

                  const listHeight = Math.min(category.items.length * 32, 192);

                  const hoveredItem = category.items.find(
                    (item) => item.sku_id === hovered,
                  );

                  return (
                    <div
                      key={category.category}
                      style={{
                        marginBottom: space.sm,
                        padding: space.sm,
                        background: colors.surface,
                        borderRadius: radius.sm,
                        border: `1px solid ${colors.border}`,
                        minWidth: 0,
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          flexWrap: "wrap",
                          gap: space.xs,
                          marginBottom: space.xs,
                        }}
                      >
                        <span
                          style={{
                            fontSize: 13,
                            fontWeight: 500,
                          }}
                        >
                          {category.category}
                        </span>

                        <span
                          style={{
                            fontSize: 12,
                            color: statusColor,
                            fontWeight: 600,
                          }}
                        >
                          {t("inventoryHeatmap.units", {
                            count: formatNumber(category.quantity),
                          })}
                        </span>
                      </div>

                      <div
                        style={{
                          height: 5,
                          background: colors.border,
                          borderRadius: radius.sm,
                          overflow: "hidden",
                          marginBottom: space.xs,
                        }}
                      >
                        <div
                          style={{
                            width: `${percentage}%`,
                            height: "100%",
                            background: statusColor,
                            borderRadius: radius.sm,
                          }}
                        />
                      </div>

                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          flexWrap: "wrap",
                          gap: space.xs,
                          fontSize: 11,
                          color: colors.textMuted,
                        }}
                      >
                        <span>
                          {t("inventoryHeatmap.reorderAt", {
                            count: formatNumber(category.reorderPoint),
                          })}
                        </span>

                        <span
                          style={{
                            color: statusColor,
                          }}
                        >
                          {getStatusLabel(
                            category.quantity,
                            category.reorderPoint,
                          )}
                        </span>
                      </div>

                      <div
                        style={{
                          marginTop: space.sm,
                          paddingTop: space.xs,
                          borderTop: `1px solid ${colors.border}`,
                        }}
                      >
                        <List
                          rowCount={category.items.length}
                          rowHeight={32}
                          rowComponent={InventoryItemRow}
                          rowProps={{
                            items: category.items,
                            getStatusColor,
                            getStatus,
                            hovered,
                            setHovered,
                            productNames,
                          }}
                          overscanCount={5}
                          style={{
                            height: listHeight,
                            width: "100%",
                          }}
                        />

                        {hoveredItem && (
                          <div
                            style={{
                              marginTop: space.sm,
                              padding: space.sm,
                              background: colors.surface,
                              border: `1px solid ${colors.border}`,
                              color: colors.text,
                              borderRadius: radius.sm,
                              fontSize: space.md,
                              lineHeight: 1.5,
                            }}
                            role="status"
                            aria-live="polite"
                          >
                            <div>{t("inventoryHeatmap.sku")}: {hoveredItem.sku_id}</div>

                            <div>
                              {t("inventoryHeatmap.product")}:{" "}
                              {formatProductLabel(
                                hoveredItem.sku_id,
                                productNames,
                              )}
                            </div>

                            <div>
                              {t("inventoryHeatmap.category")}:{" "}
                              {hoveredItem.category}
                            </div>

                            <div>
                              {t("inventoryHeatmap.stock")}:{" "}
                              {formatNumber(hoveredItem.quantity_on_hand)}
                            </div>

                            <div>
                              {t("inventoryHeatmap.reorderPoint")}:{" "}
                              {formatNumber(hoveredItem.reorder_point)}
                            </div>

                            <div>
                              {t("inventoryHeatmap.daysRemaining")}:{" "}
                              {hoveredItem.avg_daily_demand > 0
                                ? formatNumber(
                                    Math.ceil(
                                      hoveredItem.quantity_on_hand /
                                        hoveredItem.avg_daily_demand,
                                    ),
                                  )
                                : formatNumber(0)}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>

        <div
          style={{
            display: "flex",
            gap: space.md,
            marginTop: space.md,
            flexWrap: "wrap",
            fontSize: 11,
            color: colors.textMuted,
          }}
        >
          <span>
            <span
              style={{
                display: "inline-block",
                width: 8,
                height: 8,
                borderRadius: "50%",
                background: colors.success,
                marginRight: space.xs,
              }}
            />
            {t("inventoryHeatmap.status.healthy")}
          </span>

          <span>
            <span
              style={{
                display: "inline-block",
                width: 8,
                height: 8,
                borderRadius: "50%",
                background: colors.warning,
                marginRight: space.xs,
              }}
            />
            {t("inventoryHeatmap.status.lowSoon")}
          </span>

          <span>
            <span
              style={{
                display: "inline-block",
                width: 8,
                height: 8,
                borderRadius: "50%",
                background: colors.danger,
                marginRight: space.xs,
              }}
            />
            {t("inventoryHeatmap.status.needsReorder")}
          </span>
        </div>
      </CardContent>
    </Card>
  );
}

export default memo(InventoryHeatmap);
