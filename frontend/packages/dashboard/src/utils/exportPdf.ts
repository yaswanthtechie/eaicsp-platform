import type { jsPDF } from "jspdf";
import type { InventoryItem } from "../types/forecast";
import type { SupplierRiskItem, ShipmentStatus } from "../types/dashboard";
import type { UserRole } from "../mocks/user";
import {
    formatProductLabel,
    formatWarehouseLabel,
} from "../api/inventory";
import i18n from "../i18n";
import {
    formatNumber,
    formatPercentage,
    formatDate,
} from "./formatting";
import { colors, space, radius } from "../tokens";

interface PdfExportData {
    role: UserRole;
    inventory: InventoryItem[];
    productNames: Record<string, string>;
    warehouseNames: Record<string, string>;
    suppliers: SupplierRiskItem[];
    shipments: ShipmentStatus;
    filters: {
        warehouse: string;
        category: string;
        startDate: string;
        endDate: string;
    };
    kpis: {
        title: string;
        value: number;
    }[];
}

const translate = (key: string): string => i18n.t(key);

const translateKpiTitle = (title: string): string => {
    const knownKpiKeys: Record<string, string> = {
        "Forecast Accuracy": "kpis.forecastAccuracy",
        "SKUs": "kpis.skus",
        "Total Units": "kpis.totalUnits",
        "Low Stock": "kpis.lowStock",
        "Alerts": "kpis.alerts",
        "Warehouse SKUs": "kpis.warehouseSkus",
        "Warehouse Units": "kpis.warehouseUnits",
        "Warehouse Alerts": "dashboard.warehouseAlerts",
        "Reorder Items": "kpis.reorderItems",
    };

    const translationKey = knownKpiKeys[title];

    if (translationKey && i18n.exists(translationKey)) {
        return translate(translationKey);
    }

    return title;
};

const addSectionTitle = (
    doc: jsPDF,
    title: string,
    y: number,
): number => {
    doc.setFontSize(14);
    doc.setFont("helvetica", "bold");
    doc.text(title, 20, y);

    return y + 8;
};

const addText = (
    doc: jsPDF,
    text: string,
    y: number,
): number => {
    doc.setFontSize(10);
    doc.setFont("helvetica", "normal");

    const lines = doc.splitTextToSize(text, 170);
    doc.text(lines, 20, y);

    return y + 6 * lines.length;
};

const checkPageSpace = (
    doc: jsPDF,
    y: number,
): number => {
    if (y > 275) {
        doc.addPage();
        return 20;
    }

    return y;
};

const escapeHtml = (value: string): string =>
    value.replace(/[&<>"']/g, (char) => {
        const entities: Record<string, string> = {
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;",
        };

        return entities[char];
    });

const renderHindiPdf = async (
    data: PdfExportData,
): Promise<void> => {
    const printWindow = window.open("", "_blank");

    if (!printWindow) {
        const error = new Error(
            "Unable to open PDF window. Allow pop-ups and try again.",
        ) as Error & { code: string };

        error.code = "POPUP_BLOCKED";
        throw error;
    }

    try {
        const {
            role,
            inventory,
            productNames,
            warehouseNames,
            suppliers,
            shipments,
            filters,
            kpis,
        } = data;

        const t = i18n.getFixedT("hi");

        const fontUrl = new URL(
            `${import.meta.env.BASE_URL}fonts/NotoSansDevanagari-Regular.ttf`,
            window.location.href,
        ).href;

        const row = (
            label: string,
            value: string | number,
        ): string =>
            `<p><strong>${escapeHtml(label)}:</strong> ${escapeHtml(String(value))}</p>`;

        const section = (
            title: string,
            content: string,
        ): string =>
            `<section><h2>${escapeHtml(title)}</h2>${content}</section>`;

        const kpiKeys: Record<string, string> = {
            "Forecast Accuracy": "kpis.forecastAccuracy",
            "SKUs": "dashboard.skus",
            "Total Units": "dashboard.totalUnits",
            "Low Stock": "dashboard.lowStock",
            "Alerts": "dashboard.alerts",
            "Warehouse SKUs": "dashboard.warehouseSkus",
            "Warehouse Units": "dashboard.warehouseUnits",
            "Warehouse Alerts": "dashboard.warehouseAlerts",
            "Reorder Items": "dashboard.reorderItems",
        };

        const lowStockItems = inventory.filter(
            (item) => item.needs_reorder,
        );

        const totalUnits = inventory.reduce(
            (total, item) => total + item.quantity_on_hand,
            0,
        );

        let html = `<h1>${escapeHtml(t("pdf.title"))}</h1>`;

        html += row(
            t("pdf.role"),
            role === "ceo"
                ? t("roles.ceo")
                : t("roles.warehouseManager"),
        );

        // Dashboard filters
        html += section(
            t("pdf.dashboardFilters"),
            row(
                t("pdf.warehouse"),
                filters.warehouse.toLowerCase() === "all"
                    ? t("filters.allWarehouses")
                    : formatWarehouseLabel(
                        filters.warehouse,
                        warehouseNames,
                    ),
            ) +
            row(
                t("pdf.category"),
                filters.category.toLowerCase() === "all"
                    ? t("filters.allCategories")
                    : filters.category,
            ) +
            row(
                t("pdf.startDate"),
                filters.startDate
                    ? formatDate(filters.startDate)
                    : t("pdf.notSelected"),
            ) +
            row(
                t("pdf.endDate"),
                filters.endDate
                    ? formatDate(filters.endDate)
                    : t("pdf.notSelected"),
            ),
        );

        html += section(
            t("pdf.kpiSummary"),
            kpis.map((kpi) => {
                const key = kpiKeys[kpi.title];

                const title =
                    key && i18n.exists(key, { lng: "hi" })
                        ? t(key)
                        : kpi.title;

                return row(title, formatNumber(kpi.value));
            }).join(""),
        );

        html += section(
            t("pdf.inventorySummary"),
            row(
                t("pdf.filteredInventoryItems"),
                formatNumber(inventory.length),
            ) +
            row(
                t("pdf.lowStockItems"),
                formatNumber(lowStockItems.length),
            ) +
            row(
                t("pdf.totalUnits"),
                formatNumber(totalUnits),
            ),
        );

        html += section(
            t("pdf.shipmentStatus"),
            row(t("pdf.totalShipments"), formatNumber(shipments.total)) +
            row(t("pdf.pending"), formatNumber(shipments.pending)) +
            row(t("pdf.inTransit"), formatNumber(shipments.in_transit)) +
            row(t("pdf.delivered"), formatNumber(shipments.delivered)) +
            row(t("pdf.delayed"), formatNumber(shipments.delayed)) +
            row(t("pdf.cancelled"), formatNumber(shipments.cancelled)),
        );

        if (role === "ceo") {
            html += section(
                t("pdf.supplierRisk"),
                suppliers.map((supplier) =>
                    row(
                        supplier.supplier,
                        `${t("pdf.risk")} ${formatPercentage(supplier.risk_score)}`,
                    ),
                ).join(""),
            );
        }

        html += section(
            t("pdf.inventoryDetails"),
            inventory.slice(0, 40).map((item) =>
                row(
                    formatProductLabel(item.sku_id, productNames),
                    `${formatWarehouseLabel(item.warehouse_id, warehouseNames)} | ${t("pdf.quantity")}: ${formatNumber(item.quantity_on_hand)}`,
                ),
            ).join("") +
            (inventory.length > 40
                ? `<p>${escapeHtml(
                    t("pdf.showingFirstItems")
                        .replace("{{count}}", formatNumber(40))
                        .replace(
                            "{{total}}",
                            formatNumber(inventory.length),
                        ),
                )}</p>`
                : ""),
        );

        const printDocument = printWindow.document;

        printDocument.open();
        printDocument.write(`
            <!DOCTYPE html>
            <html lang="hi">
            <head>
                <meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <title>${escapeHtml(t("pdf.title"))}</title>

                <style>
                    @font-face {
                        font-family: "Noto Sans Devanagari";
                        src: url("${fontUrl}") format("truetype");
                        font-style: normal;
                        font-weight: 400;
                        font-display: block;
                    }

                    * {
                        box-sizing: border-box;
                    }

                    body {
                        font-family:
                            "Noto Sans Devanagari",
                            Arial,
                            sans-serif;
                        font-size: 13px;
                        line-height: 1.8;
                        color: ${colors.text};
                        background: ${colors.bg};
                        padding: ${space.lg}px;
                    }

                    h1 {
                        font-size: 22px;
                        margin-bottom: 20px;
                    }

                    h2 {
                        font-size: 16px;
                        margin-top: 20px;
                        border-bottom: 1px solid ${colors.border};
                        padding-bottom: ${space.xs}px;
                    }

                    p {
                        margin: 6px 0;
                        overflow-wrap: anywhere;
                    }

                    strong {
                        font-weight: 700;
                    }

                    section {
                        break-inside: auto;
                        border-radius: ${radius.sm}px;
                    }

                    @page {
                        size: A4;
                        margin: 15mm;
                    }

                    @media print {
                        body {
                            padding: 0;
                            color: ${colors.printText};
                            background: ${colors.printBackground};
                            -webkit-print-color-adjust: exact;
                            print-color-adjust: exact;
                        }

                        h1,
                        h2 {
                            break-after: avoid;
                        }
                    }
                </style>
            </head>

            <body>
                ${html}
            </body>
            </html>
        `);

        printDocument.close();

        // Wait until the Hindi font has loaded.
        await printDocument.fonts.load(
            '13px "Noto Sans Devanagari"',
            "हिंदी परीक्षण",
        );

        await printDocument.fonts.ready;

        if (
            !printDocument.fonts.check(
                '13px "Noto Sans Devanagari"',
                "हिंदी परीक्षण",
            )
        ) {
            throw new Error("Hindi PDF font failed to load.");
        }

        // Allow the browser to finish layout before printing.
        await new Promise<void>((resolve) => {
            printWindow.requestAnimationFrame(() => resolve());
        });

        printWindow.focus();
        printWindow.print();
    } catch (error) {
        printWindow.close();
        throw error;
    }
};

export const exportDashboardPdf = async (
    data: PdfExportData,
): Promise<void> => {
    // Hindi uses Chrome's native PDF rendering.
    // Keep this before the dynamic jsPDF import.
    if (
        (i18n.resolvedLanguage ?? i18n.language)
            .toLowerCase()
            .startsWith("hi")
    ) {
        await renderHindiPdf(data);
        return;
    }

    // English continues to use jsPDF.
    const {
        role,
        inventory,
        productNames,
        warehouseNames,
        suppliers,
        shipments,
        filters,
        kpis,
    } = data;

    const { jsPDF: JsPdf } = await import("jspdf");
    const doc = new JsPdf();

    let y = 20;

    doc.setFontSize(20);
    doc.setFont("helvetica", "bold");
    doc.text(translate("pdf.title"), 20, y);

    y += 10;

    doc.setFontSize(10);
    doc.setFont("helvetica", "normal");

    const roleLabel =
        role === "ceo"
            ? translate("roles.ceo")
            : translate("roles.warehouseManager");

    doc.text(`${translate("pdf.role")}: ${roleLabel}`, 20, y);

    y += 12;

    y = addSectionTitle(
        doc,
        translate("pdf.dashboardFilters"),
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.warehouse")}: ${formatWarehouseLabel(filters.warehouse, warehouseNames)}`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.category")}: ${
            filters.category.toLowerCase() === "all"
                ? translate("filters.allCategories")
                : filters.category
        }`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.startDate")}: ${
            filters.startDate
                ? formatDate(filters.startDate)
                : translate("pdf.notSelected")
        }`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.endDate")}: ${
            filters.endDate
                ? formatDate(filters.endDate)
                : translate("pdf.notSelected")
        }`,
        y,
    );

    y += 6;

    y = addSectionTitle(
        doc,
        translate("pdf.kpiSummary"),
        y,
    );

    kpis.forEach((kpi) => {
        y = checkPageSpace(doc, y);

        y = addText(
            doc,
            `${translateKpiTitle(kpi.title)}: ${formatNumber(kpi.value)}`,
            y,
        );
    });

    y += 6;

    y = addSectionTitle(
        doc,
        translate("pdf.inventorySummary"),
        y,
    );

    const lowStockItems = inventory.filter(
        (item) => item.needs_reorder,
    );

    y = addText(
        doc,
        `${translate("pdf.filteredInventoryItems")}: ${formatNumber(inventory.length)}`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.lowStockItems")}: ${formatNumber(lowStockItems.length)}`,
        y,
    );

    const totalUnits = inventory.reduce(
        (total, item) => total + item.quantity_on_hand,
        0,
    );

    y = addText(
        doc,
        `${translate("pdf.totalUnits")}: ${formatNumber(totalUnits)}`,
        y,
    );

    y += 6;

    y = addSectionTitle(
        doc,
        translate("pdf.shipmentStatus"),
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.totalShipments")}: ${formatNumber(shipments.total)}`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.pending")}: ${formatNumber(shipments.pending)}`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.inTransit")}: ${formatNumber(shipments.in_transit)}`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.delivered")}: ${formatNumber(shipments.delivered)}`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.delayed")}: ${formatNumber(shipments.delayed)}`,
        y,
    );

    y = addText(
        doc,
        `${translate("pdf.cancelled")}: ${formatNumber(shipments.cancelled)}`,
        y,
    );

    if (role === "ceo") {
        y += 6;

        y = checkPageSpace(doc, y);

        y = addSectionTitle(
            doc,
            translate("pdf.supplierRisk"),
            y,
        );

        suppliers.forEach((supplier) => {
            y = checkPageSpace(doc, y);

            y = addText(
                doc,
                `${supplier.supplier}: ${translate("pdf.risk")} ${formatPercentage(supplier.risk_score)}`,
                y,
            );
        });
    }

    y += 6;

    y = checkPageSpace(doc, y);

    y = addSectionTitle(
        doc,
        translate("pdf.inventoryDetails"),
        y,
    );

    inventory.slice(0, 40).forEach((item) => {
        y = checkPageSpace(doc, y);

        const productLabel = formatProductLabel(
            item.sku_id,
            productNames,
        );

        const warehouseLabel = formatWarehouseLabel(
            item.warehouse_id,
            warehouseNames,
        );

        const line =
            `${productLabel} | ${warehouseLabel} | ` +
            `${translate("pdf.quantity")}: ${formatNumber(item.quantity_on_hand)}`;

        y = addText(doc, line, y);
    });

    if (inventory.length > 40) {
        y = checkPageSpace(doc, y);

        y = addText(
            doc,
            translate("pdf.showingFirstItems")
                .replace("{{count}}", formatNumber(40))
                .replace("{{total}}", formatNumber(inventory.length)),
            y,
        );
    }

    doc.save("executive-dashboard-report.pdf");
};
