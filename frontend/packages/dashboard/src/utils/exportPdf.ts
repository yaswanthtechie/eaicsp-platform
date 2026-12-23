import type {jsPDF} from "jspdf";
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

const HINDI_FONT_NAME = "NotoSansDevanagari";
const HINDI_FONT_FILE = "NotoSansDevanagari-Regular.ttf";

const translate = (key: string): string => i18n.t(key);

const isHindi = (): boolean =>
    (i18n.resolvedLanguage ?? i18n.language)
        .toLowerCase()
        .startsWith("hi");

const getFontName = (): string =>
    isHindi() ? HINDI_FONT_NAME : "helvetica";

const getFontStyle = (style: "normal" | "bold"): string =>
    isHindi() ? "normal" : style;

const registerHindiFont = async (doc: jsPDF): Promise<void> => {
    const fontUrl =
        `${import.meta.env.BASE_URL}fonts/${HINDI_FONT_FILE}`;

    const response = await fetch(fontUrl);

    if (!response.ok) {
        throw new Error(
            `Unable to load Hindi PDF font: ${response.status}`,
        );
    }

    const fontBuffer = await response.arrayBuffer();
    const bytes = new Uint8Array(fontBuffer);

    let binary = "";

    for (let index = 0; index < bytes.length; index += 1) {
        binary += String.fromCharCode(bytes[index]);
    }

    const base64 = btoa(binary);

    doc.addFileToVFS(HINDI_FONT_FILE, base64);
    doc.addFont(
        HINDI_FONT_FILE,
        HINDI_FONT_NAME,
        "normal",
    );
};

const translateKpiTitle = (title: string): string => {
    const knownKpiKeys: Record<string, string> = {
        "Forecast Accuracy": "kpis.forecastAccuracy",
    };

    const translationKey = knownKpiKeys[title];

    if (translationKey && i18n.exists(translationKey)) {
        return translate(translationKey);
    }

    return title;
};

const setPdfFont = (
    doc: jsPDF,
    style: "normal" | "bold",
): void => {
    doc.setFont(getFontName(), getFontStyle(style));
};

const addSectionTitle = (
    doc: jsPDF,
    title: string,
    y: number
): number => {
    doc.setFontSize(14);
    setPdfFont(doc, "bold");
    doc.text(title, 20, y);

    return y + 8;
};

const addText = (
    doc: jsPDF,
    text: string,
    y: number
): number => {
    doc.setFontSize(10);
    setPdfFont(doc, "normal");

    const lines = doc.splitTextToSize(text, 170);
    doc.text(lines, 20, y);

    return y + 6 * lines.length;
};

const checkPageSpace = (
    doc: jsPDF,
    y: number
): number => {
    if (y > 275) {
        doc.addPage();
        return 20;
    }

    return y;
};

export const exportDashboardPdf = async ({
    role,
    inventory,
    productNames,
    warehouseNames,
    suppliers,
    shipments,
    filters,
    kpis
}: PdfExportData): Promise<void> => {
    const {jsPDF: JsPdf} = await import("jspdf");
    
    const doc = new JsPdf();

    if (isHindi()) {
        await registerHindiFont(doc);
    }

    let y = 20;

    doc.setFontSize(20);
    setPdfFont(doc, "bold");
    doc.text(translate("pdf.title"), 20, y);

    y += 10;

    doc.setFontSize(10);
    setPdfFont(doc, "normal");

    const roleLabel =
        role === "ceo"
            ? translate("roles.ceo")
            : translate("roles.warehouseManager");

    doc.text(`${translate("pdf.role")}: ${roleLabel}`, 20, y);

    y += 12;

    y = addSectionTitle(
        doc,
        translate("pdf.dashboardFilters"),
        y
    );

    y = addText(
        doc,
        `${translate("pdf.warehouse")}: ${formatWarehouseLabel(filters.warehouse, warehouseNames)}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.category")}: ${filters.category}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.startDate")}: ${
            filters.startDate
                ? formatDate(filters.startDate)
                : translate("pdf.notSelected")
        }`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.endDate")}: ${
            filters.endDate
                ? formatDate(filters.endDate)
                : translate("pdf.notSelected")
        }`,
        y
    );

    y += 6;

    y = addSectionTitle(
        doc,
        translate("pdf.kpiSummary"),
        y
    );

    kpis.forEach((kpi) => {
        y = checkPageSpace(doc, y);

        y = addText(
            doc,
            `${translateKpiTitle(kpi.title)}: ${formatNumber(kpi.value)}`,
            y
        );
    });

    y += 6;

    y = addSectionTitle(
        doc,
        translate("pdf.inventorySummary"),
        y
    );

    const lowStockItems = inventory.filter(
        (item) => item.needs_reorder
    );

    y = addText(
        doc,
        `${translate("pdf.filteredInventoryItems")}: ${formatNumber(inventory.length)}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.lowStockItems")}: ${formatNumber(lowStockItems.length)}`,
        y
    );

    const totalUnits = inventory.reduce(
        (total, item) =>
            total + item.quantity_on_hand,
        0
    );

    y = addText(
        doc,
        `${translate("pdf.totalUnits")}: ${formatNumber(totalUnits)}`,
        y
    );

    y += 6;

    y = addSectionTitle(
        doc,
        translate("pdf.shipmentStatus"),
        y
    );

    y = addText(
        doc,
        `${translate("pdf.totalShipments")}: ${formatNumber(shipments.total)}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.pending")}: ${formatNumber(shipments.pending)}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.inTransit")}: ${formatNumber(shipments.in_transit)}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.delivered")}: ${formatNumber(shipments.delivered)}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.delayed")}: ${formatNumber(shipments.delayed)}`,
        y
    );

    y = addText(
        doc,
        `${translate("pdf.cancelled")}: ${formatNumber(shipments.cancelled)}`,
        y
    );

    if (role === "ceo") {
        y += 6;

        y = checkPageSpace(doc, y);

        y = addSectionTitle(
            doc,
            translate("pdf.supplierRisk"),
            y
        );

        suppliers.forEach((supplier) => {
            y = checkPageSpace(doc, y);

            y = addText(
                doc,
                `${supplier.supplier}: ${translate("pdf.risk")} ${formatPercentage(supplier.risk_score)}`,
                y
            );

        });
    }

    y += 6;

    y = checkPageSpace(doc, y);

    y = addSectionTitle(
        doc,
        translate("pdf.inventoryDetails"),
        y
    );

    inventory.slice(0, 40).forEach((item) => {
        y = checkPageSpace(doc, y);

        const productLabel = formatProductLabel(item.sku_id, productNames);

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
            y
        );
    }

    doc.save("executive-dashboard-report.pdf");
};