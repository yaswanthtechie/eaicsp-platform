import { Button } from "@/components/ui/button";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { InventoryItem } from "../../types/forecast";
import type {
    SupplierRiskItem,
    ShipmentStatus,
} from "../../types/dashboard";
import type { UserRole } from "../../mocks/user";
import { exportDashboardPdf } from "../../utils/exportPdf";
import { colors } from "../../tokens";

type PdfExportError = Error & {
    code?: string;
};

interface ExportPdfButtonProps {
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

const ExportPdfButton = ({
    role,
    inventory,
    productNames,
    warehouseNames,
    suppliers,
    shipments,
    filters,
    kpis,
}: ExportPdfButtonProps) => {
    const { t } = useTranslation();
    const [exporting, setExporting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const handlePdfExport = async (): Promise<void> => {
        setExporting(true);
        setError(null);

        try {
            await exportDashboardPdf({
                role,
                inventory,
                productNames,
                warehouseNames,
                suppliers,
                shipments,
                filters,
                kpis,
            });
        } catch (err) {
            if (
                err instanceof Error &&
                (err as PdfExportError).code === "POPUP_BLOCKED"
            ) {
                setError(t("exportPdf.popupBlocked"));
            } else {
                setError(t("exportPdf.error"));
            }
        } finally {
            setExporting(false);
        }
    };

    return (
        <div>
            <Button
                type="button"
                variant="outline"
                size="lg" 
                onClick={handlePdfExport}
                disabled={exporting}
                aria-busy={exporting}
            >
                {exporting ? t("exportPdf.exporting") : t("exportPdf.button")}
            </Button>

            {error && (
                <p role="alert" style={{ color: colors.danger, margin: 0 }}>
                    {error}
                </p>
            )}
        </div>
    );
};

export default ExportPdfButton;