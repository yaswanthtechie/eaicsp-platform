import { afterEach, describe, expect, it, vi } from "vitest";
import i18n from "../i18n";
import { exportDashboardPdf } from "../utils/exportPdf";

const textMock = vi.fn();
const saveMock = vi.fn();

vi.mock("jspdf", () => ({
    jsPDF: class {
        setFontSize = vi.fn();

        setFont = vi.fn();

        text = textMock;

        splitTextToSize = vi.fn(
            (text: string) => [text]
        );

        addPage = vi.fn();

        save = saveMock;
    },
}));

describe("exportDashboardPdf", () => {
    afterEach(() => {
        vi.clearAllMocks();
    });

    const inventory = [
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

    const suppliers = [
        {
            supplier: "Big Basket",
            risk_score: 0.81,
            confidence: 0.94,
            sentiment_breakdown: {
                positive: 0.6,
                negative: 0.1,
                neutral: 0.3,
            },
        },
    ];

    const shipments = {
        total: 150,
        pending: 20,
        in_transit: 28,
        delivered: 82,
        delayed: 10,
        cancelled: 10,
    };

    const filters = {
        warehouse: "WH-BLR-01",
        category: "Stationery",
        startDate: "2026-09-01",
        endDate: "2026-09-24",
    };

    const kpis = [
        {
            title: "Forecast Accuracy",
            value: 90,
        },
    ];

    it("exports PDF for CEO", async () => {
        await exportDashboardPdf({
            role: "ceo",
            inventory,
            productNames: {
                "SKU-000001": "Kestrel Sticky Notes - Pack of 10 1",
            },
            warehouseNames: {
                "WH-BLR-01": "Bangalore Warehouse",
            },
            suppliers,
            shipments,
            filters,
            kpis,
        });

        expect(textMock).toHaveBeenCalledWith(
            "Supplier Risk",
            20,
            182
        );

        expect(saveMock).toHaveBeenCalledWith(
            "executive-dashboard-report.pdf"
        );
    });

    it("exports PDF for warehouse manager", async () => {
        await exportDashboardPdf({
            role: "warehouse_manager",
            inventory,
            productNames: {
                "SKU-000001": "Kestrel Sticky Notes - Pack of 10 1",
            },
            warehouseNames: {
                "WH-BLR-01": "Bangalore Warehouse",
            },
            suppliers,
            shipments,
            filters,
            kpis,
        });

        expect(textMock).toHaveBeenCalledWith(
            "Role: Warehouse Manager",
            20,
            30
        );

        expect(textMock).toHaveBeenCalledWith(
            ["Warehouse: Bangalore Warehouse (WH-BLR-01)"],
            20,
            50
        );

        expect(textMock).toHaveBeenCalledWith(
            ["Category: Stationery"],
            20,
            56
        );

        expect(textMock).toHaveBeenCalledWith(
            [
                "Kestrel Sticky Notes - Pack of 10 1 (SKU-000001) | Bangalore Warehouse (WH-BLR-01) | Quantity: 100",
            ],
            20,
            190
        );

        expect(
            textMock.mock.calls.some(
                (call) => call[0] === "Supplier Risk"
            )
        ).toBe(false);

        expect(saveMock).toHaveBeenCalledWith(
            "executive-dashboard-report.pdf"
        );
    });

    it("exports PDF using the Hindi browser print path", async () => {
        const printDocument = {
            open: vi.fn(),
            write: vi.fn(),
            close: vi.fn(),
            fonts: {
                load: vi.fn().mockResolvedValue([]),
                ready: Promise.resolve(),
                check: vi.fn().mockReturnValue(true),
            },
        };

        const printWindow = {
            document: printDocument,
            requestAnimationFrame: vi.fn((callback: FrameRequestCallback) => {
                callback(0);
                return 1;
            }),
            focus: vi.fn(),
            print: vi.fn(),
            close: vi.fn(),
        };

        const openSpy = vi.spyOn(window, "open").mockReturnValue(
            printWindow as unknown as Window,
        );

        try {
            await i18n.changeLanguage("hi");

            await exportDashboardPdf({
                role: "ceo",
                inventory,
                productNames: {
                    "SKU-000001": "Kestrel Sticky Notes - Pack of 10 1",
                },
                warehouseNames: {
                    "WH-BLR-01": "Bangalore Warehouse",
                },
                suppliers,
                shipments,
                filters,
                kpis,
            });

            const html = printDocument.write.mock.calls[0][0] as string;

            expect(openSpy).toHaveBeenCalledWith("", "_blank");
            expect(html).toContain('<html lang="hi">');
            expect(html).toContain("Noto Sans Devanagari");
            expect(html).toContain("NotoSansDevanagari-Regular.ttf");
            expect(html).toContain(i18n.t("pdf.title", { lng: "hi" }));

            expect(printDocument.fonts.load).toHaveBeenCalled();
            expect(printDocument.fonts.check).toHaveBeenCalled();

            expect(printWindow.focus).toHaveBeenCalled();
            expect(printWindow.print).toHaveBeenCalled();

            expect(saveMock).not.toHaveBeenCalled();
        } finally {
            await i18n.changeLanguage("en");
            openSpy.mockRestore();
        }
    });
});