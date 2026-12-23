import type { InventoryItem } from "../types/forecast";
import type { SupplierRiskItem, ShipmentStatus } from "../types/dashboard";
import { formatWarehouseLabel } from "../api/inventory";
import i18n from "../i18n";
import {
  formatList,
  formatNumber,
  formatPercentage,
} from "./formatting";

export function generateInventoryInsight(
  inventory: InventoryItem[],
): string {
  if (inventory.length === 0) {
    return i18n.t("insights.noInventoryData");
  }

  const lowStockCount = inventory.filter(
    (item) => item.needs_reorder,
  ).length;

  const percentage = Math.round(
    (lowStockCount / inventory.length) * 100,
  );

  return i18n.t("insights.inventoryReorder", {
        percentage: formatPercentage(percentage / 100),
    });
}

export function generateWarehouseInsight(
  inventory: InventoryItem[],
  warehouseNames: Record<string, string> = {},
): string {
  if (inventory.length === 0) {
    return i18n.t("insights.noInventoryData");
  }

  const getWarehouseLabel = (warehouseId: string) =>
    formatWarehouseLabel(warehouseId, warehouseNames);

  const warehouseCounts = new Map<string, number>();

  inventory
    .filter((item) => item.needs_reorder)
    .forEach((item) => {
      const count = warehouseCounts.get(item.warehouse_id) ?? 0;
      warehouseCounts.set(item.warehouse_id, count + 1);
    });

  if (warehouseCounts.size === 0) {
    return i18n.t("insights.noReorderItems");
  }

  const rankedWarehouses = Array.from(warehouseCounts.entries()).sort(
    ([warehouseA, countA], [warehouseB, countB]) =>
      countB - countA || warehouseA.localeCompare(warehouseB),
  );

  const totalLowStock = inventory.filter((item) => item.needs_reorder).length;

  let runningCount = 0;
  let lastIncludedCount = 0;
  const topWarehouses: string[] = [];

  for (const [warehouse, count] of rankedWarehouses) {
    const coveredHalf = runningCount / totalLowStock >= 0.5;

    // Stop once we cover at least half -- but never split a tie:
    // a warehouse with the same count as the last one included
    // is included too.
    if (coveredHalf && count < lastIncludedCount) {
      break;
    }

    topWarehouses.push(warehouse);
    runningCount += count;
    lastIncludedCount = count;
  }

  // Everything tied -> there is no "top" warehouse; say so plainly.
  if (
    rankedWarehouses.length > 1 &&
    topWarehouses.length === rankedWarehouses.length &&
    rankedWarehouses[0][1] === rankedWarehouses[rankedWarehouses.length - 1][1]
  ) {
    return i18n.t("insights.warehousesEvenlySpread", {
        count: formatNumber(rankedWarehouses.length),
    });
  }

  const percentage = Math.round((runningCount / totalLowStock) * 100);

  const formattedPercentage = formatPercentage(percentage / 100);

  const warehouseLabels = topWarehouses.map(getWarehouseLabel);

  if (topWarehouses.length === 1) {
    return i18n.t("insights.oneWarehouse", {
        warehouse: warehouseLabels[0],
        percentage: formattedPercentage,
    });
  }
  if (topWarehouses.length === 2) {
    return i18n.t("insights.twoWarehouses", {
        first: warehouseLabels[0],
        second: warehouseLabels[1],
        percentage: formattedPercentage,
    });
  }

  return i18n.t("insights.multipleWarehouses", {
    warehouses: formatList(warehouseLabels),
    percentage: formattedPercentage,
  });
}

export function generateSupplierInsight(
  suppliers: SupplierRiskItem[],
): string {
  if (suppliers.length === 0) {
    return i18n.t("insights.noSupplierData");
  }

  let highestRisk = suppliers[0];

  suppliers.forEach((supplier) => {
    if (supplier.risk_score > highestRisk.risk_score) {
      highestRisk = supplier;
    }
  });

  const percentage = Math.round(highestRisk.risk_score * 100);

  return i18n.t("insights.highestSupplierRisk", {
      supplier: highestRisk.supplier,
      percentage: formatPercentage(percentage / 100),
  });
}

export function generateShipmentInsight(
  shipments: ShipmentStatus,
): string {
  if (shipments.total === 0) {
    return i18n.t("insights.noShipmentData");
  }

  const percentage = Math.round(
    (shipments.delayed / shipments.total) * 100,
  );

  return i18n.t("insights.delayedShipments", {
      percentage: formatPercentage(percentage / 100),
  });
}