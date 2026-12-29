import { afterEach, describe, expect, it, vi } from "vitest";
import type { InventoryItem } from "../types/forecast";
import type {
    ShipmentStatus,
    SupplierRiskItem,
} from "../types/dashboard";
import { exportDashboardCsv } from "../utils/exportCsv";
import i18n from "../i18n";
import {
    formatNumber,
    formatPercentage,
} from "../utils/formatting";

const initialLanguage = i18n.language;

describe("exportDashboardCsv", () => {
    afterEach(async() => {
        vi.restoreAllMocks();
        vi.unstubAllGlobals();
        await i18n.changeLanguage(initialLanguage);
    });

    it("creates and downloads the inventory CSV file", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "Kestrel Sticky Notes - Pack of 10 1",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 100,
                reorder_point: 20,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn(() => "blob:test");
        const revokeObjectURL = vi.fn();
        const click = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL,
        });

        const link = document.createElement("a");
        link.click = click;

        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: {
                "SKU-000001": 'Kestrel Sticky Notes - Pack of 10 1, "Premium"\nPack (SKU-000001)"',
            },
            warehouseNames: {},
        });

        expect(createObjectURL).toHaveBeenCalledTimes(1);
        expect(link.download).toBe("inventory-export.csv");
        expect(click).toHaveBeenCalledTimes(1);
        expect(revokeObjectURL).toHaveBeenCalledWith("blob:test");
    });

    it("escapes commas, quotes and new lines", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: 'Kestrel Sticky Notes - Pack of 10 1, "Premium"\nPack (SKU-000001)"',
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 100,
                reorder_point: 20,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();
        const revokeObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL,
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: {
                "SKU-000001": 'Kestrel Sticky Notes - Pack of 10 1, "Premium"\nPack',
            },
            warehouseNames: {},
        });

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv).toContain('"Kestrel Sticky Notes - Pack of 10 1, ""Premium""\nPack (SKU-000001)"');
    });

    it("protects values starting with =", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "=SUM(A1:A2)",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 100,
                reorder_point: 20,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: { "SKU-000001": "=SUM(A1:A2)" },
            warehouseNames: {},
        });

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv).toContain("'=SUM(A1:A2)");
    });

    it("protects values starting with +", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "+123",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 100,
                reorder_point: 20,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: { "SKU-000001": "+123" },
            warehouseNames: {},
        });

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv).toContain("'+123");
    });

    it("protects values starting with -", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "-123",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 100,
                reorder_point: 20,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: { "SKU-000001": "-123" },
            warehouseNames: {},
        });

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv).toContain("'-123");
    });

    it("protects values starting with @", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "@SUM(A1:A2)",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 100,
                reorder_point: 20,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: { "SKU-000001": "@SUM(A1:A2)" },
            warehouseNames: {},
        });

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv).toContain("'@SUM(A1:A2)");
    });

    it("exports supplier data with percentage formatting", async () => {
        const suppliers: SupplierRiskItem[] = [
            {
                supplier: "Big Basket",
                risk_score: 0.81,
                confidence: 0.94,
                sentiment_breakdown: {
                    positive: 0.1,
                    negative: 0.7,
                    neutral: 0.2,
                },
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("suppliers", suppliers);

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(link.download).toBe("suppliers-export.csv");
        expect(csv).toContain(
            [
                i18n.t("export.supplier"),
                i18n.t("export.riskScore"),
                i18n.t("export.confidence"),
                i18n.t("export.positiveSentiment"),
                i18n.t("export.negativeSentiment"),
                i18n.t("export.neutralSentiment"),
            ].join(","),
        );
        expect(csv).toContain(
            [
                "Big Basket",
                formatPercentage(0.81),
                formatPercentage(0.94),
                formatPercentage(0.1),
                formatPercentage(0.7),
                formatPercentage(0.2),
            ].join(","),
        );
    });

    it("exports shipment data with translated labels", async () => {
        const shipments: ShipmentStatus = {
            total: 150,
            pending: 20,
            in_transit: 28,
            delivered: 82,
            delayed: 10,
            cancelled: 10,
        };

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("shipments", shipments);

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(link.download).toBe("shipments-export.csv");
        expect(csv).toContain(
            `${i18n.t("export.metric")},${i18n.t("export.value")}`,
        );
        expect(csv).toContain(
            `${i18n.t("export.totalShipments")},${formatNumber(150)}`,
        );
        expect(csv).toContain(
            `${i18n.t("export.pending")},${formatNumber(20)}`,
        );
        expect(csv).toContain(
            `${i18n.t("export.inTransit")},${formatNumber(28)}`,
        );
        expect(csv).toContain(
            `${i18n.t("export.delivered")},${formatNumber(82)}`,
        );
        expect(csv).toContain(
            `${i18n.t("export.delayed")},${formatNumber(10)}`,
        );
        expect(csv).toContain(
            `${i18n.t("export.cancelled")},${formatNumber(10)}`,
        );
    });

    it("uses Hindi translations and Indian number formatting", async () => {
        await i18n.changeLanguage("hi");

        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "Widget",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 1234567,
                reorder_point: 20000,
                needs_reorder: true,
                avg_daily_demand: 1234.5,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory);

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();
        const headers = csv.split("\n")[0];

        expect(headers).toBe(
            [
                "export.sku",
                "export.product",
                "export.category",
                "export.warehouse",
                "export.quantityOnHand",
                "export.reorderPoint",
                "export.needsReorder",
                "export.averageDailyDemand",
            ]
                .map((key) => i18n.t(key))
                .join(","),
        );

        expect(csv).toContain(formatNumber(1234567));
        expect(csv).toContain(formatNumber(20000));
        expect(csv).toContain(formatNumber(1234.5));
        expect(csv).toContain(i18n.t("common.yes"));
    });

    it("uses Hindi translations and percentage formatting for supplier exports", async () => {
        await i18n.changeLanguage("hi");

        const suppliers: SupplierRiskItem[] = [
            {
                supplier: "Big Basket",
                risk_score: 0.81,
                confidence: 0.94,
                sentiment_breakdown: {
                    positive: 0.1,
                    negative: 0.7,
                    neutral: 0.2,
                },
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("suppliers", suppliers);

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv.split("\n")[0]).toBe(
            [
                "export.supplier",
                "export.riskScore",
                "export.confidence",
                "export.positiveSentiment",
                "export.negativeSentiment",
                "export.neutralSentiment",
            ]
                .map((key) => i18n.t(key))
                .join(","),
        );

        expect(csv).toContain(
            [
                "Big Basket",
                formatPercentage(0.81),
                formatPercentage(0.94),
                formatPercentage(0.1),
                formatPercentage(0.7),
                formatPercentage(0.2),
            ].join(","),
        );
    });

    it("does not prefix negative numbers with grouped thousands", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "Kestrel Sticky Notes - Pack of 10 1",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: -1250,
                reorder_point: 20,
                needs_reorder: true,
                avg_daily_demand: 10,
            },
            {
                sku_id: "SKU-000002",
                product_name: "Notebook",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: -100000,
                reorder_point: 20,
                needs_reorder: true,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory);

        const csv = await createObjectURL.mock.calls[0][0].text();

        expect(csv).toContain('"-1,250"');
        expect(csv).not.toContain("'-1,250");

        expect(csv).toContain('"-1,00,000"');
        expect(csv).not.toContain("'-1,00,000");
    });

    it("does not prefix -5 with an apostrophe", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "Kestrel Sticky Notes",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: -5,
                reorder_point: 20,
                needs_reorder: true,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory);

        const csv = await createObjectURL.mock.calls[0][0].text();

        expect(csv).toContain("-5");
        expect(csv).not.toContain("'-5");
    });

    it("exports product and warehouse names along with their IDs", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "Kestrel Sticky Notes - Pack of 10 1",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 120,
                reorder_point: 50,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: {
                "SKU-000001": "Kestrel Sticky Notes - Pack of 10 1",
            },
            warehouseNames: {
                "WH-BLR-01": "Bangalore Warehouse",
            },
        });

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv).toContain(
            "Kestrel Sticky Notes - Pack of 10 1 (SKU-000001)",
        );
        expect(csv).toContain(
            "Bangalore Warehouse (WH-BLR-01)",
        );
    });

    it("falls back to the product names and warehouse ID when names are missing", async () => {
        const inventory: InventoryItem[] = [
            {
                sku_id: "SKU-000001",
                product_name: "Kestrel Sticky Notes - Pack of 10 1",
                category: "Stationery",
                warehouse_id: "WH-BLR-01",
                quantity_on_hand: 120,
                reorder_point: 50,
                needs_reorder: false,
                avg_daily_demand: 10,
            },
        ];

        const createObjectURL = vi.fn();

        vi.stubGlobal("URL", {
            createObjectURL,
            revokeObjectURL: vi.fn(),
        });

        const link = document.createElement("a");
        vi.spyOn(document, "createElement").mockReturnValue(link);

        exportDashboardCsv("inventory", inventory, {
            productNames: {},
            warehouseNames: {},
        });

        const blob = createObjectURL.mock.calls[0][0] as Blob;
        const csv = await blob.text();

        expect(csv).toContain("SKU-000001");
        expect(csv).toContain("WH-BLR-01");
        expect(csv).toContain("Kestrel Sticky Notes - Pack of 10 1");
    });
});
