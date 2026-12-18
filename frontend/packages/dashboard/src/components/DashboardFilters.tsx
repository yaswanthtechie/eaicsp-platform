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
          aria-label="Warehouse filter"
        >
          <SelectValue>
            {(value: string) =>
              value === "All"
                ? "All Warehouses"
                : formatWarehouseLabel(value, warehouseNames)
            }
          </SelectValue>
        </SelectTrigger>

        <SelectContent>
          <SelectItem value="All">
            All Warehouses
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
          aria-label="Category filter"
        >
          <SelectValue>
            {(value: string) => (value === "All" ? "All Categories" : value)}
          </SelectValue>
        </SelectTrigger>

        <SelectContent>
          <SelectItem value="All">
            All Categories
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
        aria-label="Start date"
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
        aria-label="End date"
      />
    </CardContent>
  </Card>
  );
}

export default DashboardFilters;
