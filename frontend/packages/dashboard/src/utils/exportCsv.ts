import type { InventoryItem } from "../types/forecast";
import type {
    SupplierRiskItem,
    ShipmentStatus,
} from "../types/dashboard";
import {
    formatProductLabel,
    formatWarehouseLabel,
} from "../api/inventory";
import i18n from "../i18n";
import {
    formatNumber,
    formatPercentage,
} from "./formatting";

export type CsvExportView =
    | "inventory"
    | "suppliers"
    | "shipments";
export interface InventoryExportNames {
    productNames: Record<string, string>;
    warehouseNames: Record<string, string>;
}

const FORMULA_PREFIX = /^[=+\-@\t\r]/;

const escapeCsvValue = (
    value: string | number | boolean
): string => {
    let stringValue = String(value);

    const isNegativeNumber =
        typeof value === "string" &&
        /^-(?:\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d+)?$/.test(value);

    if (
        typeof value === "string" && 
        FORMULA_PREFIX.test(value) &&
        !isNegativeNumber
    ) {
        stringValue = `'${stringValue}`;
    }

    if (
        stringValue.includes(",") ||
        stringValue.includes('"') ||
        stringValue.includes("\n") ||
        stringValue.includes("\r")
    ) {
        return `"${stringValue.replace(/"/g, '""')}"`;
    }

    return stringValue;
};

const downloadCsv = (
    headers: string[],
    rows: (string | number | boolean)[][],
    filename: string
): void => {
    const csvContent = [
        headers,
        ...rows,
    ]
        .map((row) =>
            row.map(escapeCsvValue).join(",")
        )
        .join("\n");

    const BOM = "\uFEFF";

    const csvWithBom =
        i18n.language.startsWith("hi")
            ? BOM + csvContent
            : csvContent;

    const blob = new Blob(
        [csvWithBom],
        {
            type: "text/csv;charset=utf-8;",
        }
    );

    const url = URL.createObjectURL(blob);

    const link = document.createElement("a");

    link.href = url;
    link.download = filename;

    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);

    URL.revokeObjectURL(url);
};

const translate = (key: string): string =>
    i18n.t(key);

export function exportDashboardCsv(
    view: "inventory",
    data: InventoryItem[],
    names?: InventoryExportNames
): void;

export function exportDashboardCsv(
    view: "suppliers",
    data: SupplierRiskItem[]
): void;

export function exportDashboardCsv(
    view: "shipments",
    data: ShipmentStatus
): void;

export function exportDashboardCsv(
    view: CsvExportView,
    data:
        | InventoryItem[]
        | SupplierRiskItem[]
        | ShipmentStatus,
    names?: InventoryExportNames
): void {
    if (view === "inventory") {
        const inventory = data as InventoryItem[];

        const headers = [
            translate("export.sku"),
            translate("export.product"),
            translate("export.category"),
            translate("export.warehouse"),
            translate("export.quantityOnHand"),
            translate("export.reorderPoint"),
            translate("export.needsReorder"),
            translate("export.averageDailyDemand"),
        ];

        const rows = inventory.map((item) => [
            item.sku_id,
            formatProductLabel(
                item.sku_id,
                names?.productNames ?? {},
                item.product_name,
            ),
            item.category,
            formatWarehouseLabel(item.warehouse_id, names?.warehouseNames ?? {}),
            formatNumber(item.quantity_on_hand),
            formatNumber(item.reorder_point),
            item.needs_reorder ? translate("common.yes") : translate("common.no"),
            formatNumber(item.avg_daily_demand),
        ]);

        downloadCsv(
            headers,
            rows,
            "inventory-export.csv"
        );

        return;
    }

    if (view === "suppliers") {
        const suppliers = data as SupplierRiskItem[];

        const headers = [
            translate("export.supplier"),
            translate("export.riskScore"),
            translate("export.confidence"),
            translate("export.positiveSentiment"),
            translate("export.negativeSentiment"),
            translate("export.neutralSentiment"),
        ];

        const rows = suppliers.map((supplier) => [
            supplier.supplier,
            formatPercentage(supplier.risk_score),
            formatPercentage(supplier.confidence),
            formatPercentage(supplier.sentiment_breakdown.positive),
            formatPercentage(supplier.sentiment_breakdown.negative),
            formatPercentage(supplier.sentiment_breakdown.neutral),
        ]);

        downloadCsv(
            headers,
            rows,
            "suppliers-export.csv"
        );

        return;
    }

    const shipments = data as ShipmentStatus;

    const headers = [
        translate("export.metric"),
        translate("export.value"),
    ];

    const rows = [
        [translate("export.totalShipments"), formatNumber(shipments.total)],
        [translate("export.pending"), formatNumber(shipments.pending)],
        [translate("export.inTransit"), formatNumber(shipments.in_transit)],
        [translate("export.delivered"), formatNumber(shipments.delivered)],
        [translate("export.delayed"), formatNumber(shipments.delayed)],
        [translate("export.cancelled"), formatNumber(shipments.cancelled)],
    ];

    downloadCsv(
        headers,
        rows,
        "shipments-export.csv"
    );
}
