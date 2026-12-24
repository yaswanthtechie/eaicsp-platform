import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { InventoryItem } from "../types/forecast";
import type { SupplierRiskItem, ShipmentStatus } from "../types/dashboard";
import { useTranslation } from "react-i18next";

import {
    generateInventoryInsight,
    generateWarehouseInsight,
    generateSupplierInsight,
    generateShipmentInsight
} from "../utils/insights";

interface NarrativeInsightsProps {
    inventory: InventoryItem[];
    warehouseNames: Record<string, string>;
    suppliers: SupplierRiskItem[];
    shipments: ShipmentStatus;
    showSupplierInsight: boolean;
}

export default function NarrativeInsights({
    inventory,
    warehouseNames,
    suppliers,
    shipments,
    showSupplierInsight,
}: NarrativeInsightsProps) {
    const { t } = useTranslation();

    return (
        <Card className="w-full">
            <CardHeader>
                <CardTitle>{t("narrativeInsights.title")}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
                <p className="text-sm text-muted-foreground">
                    {generateInventoryInsight(inventory)}
                </p>

                <p className="text-sm text-muted-foreground">
                    {generateWarehouseInsight(inventory, warehouseNames)}
                </p>

                {showSupplierInsight && (
                    <p className="text-sm text-muted-foreground">
                        {generateSupplierInsight(suppliers)}
                    </p>
                )}

                <p className="text-sm text-muted-foreground">
                    {generateShipmentInsight(shipments)}
                </p>
            </CardContent>
        </Card>
    );
}