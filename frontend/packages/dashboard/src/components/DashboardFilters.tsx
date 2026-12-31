import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { formatWarehouseLabel } from "../api/inventory";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type { InventoryItem } from "../types/forecast";

interface DashboardFiltersProps {
  filters: {
    warehouse: string;
    category: string;
    startDate: string;
    endDate: string;
  };
  onFilterChange: (filters: {
    warehouse: string;
    category: string;
    startDate: string;
    endDate: string;
  }) => void;
  lockedWarehouse?: string;
  inventory: InventoryItem[];
  warehouseNames?: Record<string, string>;
}

function DashboardFilters({
  filters,
  onFilterChange,
  lockedWarehouse,
  inventory,
  warehouseNames = {},
}: DashboardFiltersProps) {
  const { t } = useTranslation();

  const warehouses = useMemo(
    () =>
      Array.from(
        new Set(
          inventory.map(
            (item) => item.warehouse_id,
          ),
        ),
      ),
    [inventory],
  );

  const categories = useMemo(
    () =>
      Array.from(
        new Set(
          inventory.map(
            (item) => item.category,
          ),
        ),
      ),
    [inventory],
  );

 return (
  <Card className="mb-6">
    <CardContent className="flex flex-wrap items-center gap-4 p-4">
      <Select
        value={lockedWarehouse ?? filters.warehouse}
        disabled={lockedWarehouse !== undefined}
        onValueChange={(value) => {
          if (value === null ) return;

          onFilterChange({
            ...filters,
            warehouse: value,
          });
        }}
      >
        <SelectTrigger
          className="w-[250px] cursor-pointer"
          aria-label={t("filters.warehouse")}
        >
          <SelectValue>
            {(value: string) =>
              value === "All"
                ? t("filters.allWarehouses")
                : formatWarehouseLabel(value, warehouseNames)
            }
          </SelectValue>
        </SelectTrigger>

        <SelectContent>
          <SelectItem value="All">
            {t("filters.allWarehouses")}
          </SelectItem>

          {warehouses.map((warehouseId) => (
            <SelectItem
              key={warehouseId}
              value={warehouseId}
            >
              {formatWarehouseLabel(warehouseId, warehouseNames)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <Select
        value={filters.category}
        onValueChange={(value) => {
          if (value === null) return;

          onFilterChange({
            ...filters,
            category: value,
          });
        }}
      >
        <SelectTrigger
          className="w-[180px] cursor-pointer"
          aria-label={t("filters.category")}
        >
          <SelectValue>
            {(value: string) => (value === "All" ? t("filters.allCategories") : value)}
          </SelectValue>
        </SelectTrigger>

        <SelectContent>
          <SelectItem value="All">
            {t("filters.allCategories")}
          </SelectItem>

          {categories.map((categoryName) => (
            <SelectItem
              key={categoryName}
              value={categoryName}
            >
              {categoryName}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <Input
        type="date"
        value={filters.startDate}
        onChange={(event) => {
          onFilterChange({
            ...filters,
            startDate: event.target.value,
          });
        }}
        className="w-[180px]"
        aria-label={t("filters.startDate")}
      />

      <Input
        type="date"
        value={filters.endDate}
        onChange={(event) => {
          onFilterChange({
            ...filters,
            endDate: event.target.value,
          });
        }}
        className="w-[180px]"
        aria-label={t("filters.endDate")}
      />
    </CardContent>
  </Card>
  );
}

export default DashboardFilters;
