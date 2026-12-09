import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatProductLabel, formatWarehouseLabel } from "../api/inventory";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Button } from "@/components/ui/button";

import { memo, useState } from "react";
import { List, type RowComponentProps } from "react-window";
import { colors, radius, space } from "../tokens";
import type { InventoryItem } from "../types/forecast";
import Skeleton from "./Skeleton";
interface InventoryTableProps {
  data: InventoryItem[];
  loading?: boolean;
  error?: boolean;
  onRetry?: () => void;
  productNames?: Record<string, string>;
  warehouseNames?: Record<string, string>;
}
interface InventoryRow extends InventoryItem {
  daysRemaining: number;
  expectedOrderDate: Date;
}

interface RowProps {
  items: InventoryRow[];
}

function InventoryTable({
  data,
  loading = false,
  error = false,
  onRetry,
  productNames = {},
  warehouseNames = {},
}: InventoryTableProps) {
  const inventoryData = data;
  const [showLowStock, setShowLowStock] = useState(false);
  const [search, setSearch] = useState("");

  if (loading) {
    return (
      <div
        role="status"
        aria-busy="true"
        aria-label="Loading inventory table"
        style={{
          padding: space.lg,
          background: colors.surface,
          borderRadius: radius.md,
        }}
      >
        <Skeleton width="35%" height={28} />

        <div
          style={{
            display: "flex",
            gap: space.md,
            marginTop: space.md,
          }}
        >
          <Skeleton width={180} height={36} borderRadius={radius.sm} />
          <Skeleton width={220} height={20} />
        </div>

        <div style={{ marginTop: space.md }}>
          <Skeleton width="100%" height={400} borderRadius={radius.sm} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        style={{
          minHeight: 350,
          background: colors.surface,
          padding: space.md,
          borderRadius: radius.md,
          color: colors.text,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: space.sm,
          textAlign: "center",
        }}
      >
        <h2>Something went wrong in table.</h2>

        <Button
          type="button"
          variant="outline"
          size="lg"
          onClick={onRetry}
          style={{
            padding: "8px 16px",
            cursor: "pointer",
          }}
        >
          Retry
        </Button>
      </div>
    );
  }

  if (inventoryData.length === 0) {
    return (
      <div
        style={{
          minHeight: 350,
          background: colors.surface,
          padding: space.md,
          borderRadius: radius.md,
          color: colors.text,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          textAlign: "center",
        }}
      >
        <h2>No Inventory Data Available.</h2>
      </div>
    );
  }

  const filteredInventory = inventoryData.filter((item) => {
    if (showLowStock) {
      return item.needs_reorder;
    }

    return true;
  });

  const searchedInventory: InventoryRow[] = filteredInventory
    .filter(
      (item) =>
        item.sku_id.toLowerCase().includes(search.toLowerCase()) ||
        (productNames[item.sku_id] ?? "")
          .toLowerCase()
          .includes(search.toLowerCase()),
    )
    .map((item) => {
      const daysRemaining =
        item.avg_daily_demand > 0
          ? Math.ceil(item.quantity_on_hand / item.avg_daily_demand)
          : 0;

      const expectedOrderDate = new Date();

      expectedOrderDate.setHours(0, 0, 0, 0);

      expectedOrderDate.setDate(expectedOrderDate.getDate() + daysRemaining);

      return {
        ...item,
        daysRemaining,
        expectedOrderDate,
      };
    })
    .sort(
      (a, b) => a.expectedOrderDate.getTime() - b.expectedOrderDate.getTime(),
    );

  const cellStyle = {
    padding: space.sm,
    background: colors.surface,
    color: colors.text,
    border: `1px solid ${colors.border}`,
    textAlign: "left" as const,
    whiteSpace: "nowrap" as const,
  };

  const headerStyle = {
    ...cellStyle,
    background: colors.bg,
    color: colors.text,
    fontWeight: 600,
  };

  function Row({ index, style, items }: RowComponentProps<RowProps>) {
    const item = items[index];

    return (
      <div
        role="row"
        style={{
          ...style,
          display: "grid",
          gridTemplateColumns:
            "100px 400px 120px 300px 100px 120px 130px 160px 120px",
          color: colors.text,
        }}
      >
        <div role="cell" style={cellStyle}>
          {item.sku_id}
        </div>

        <div role="cell" style={cellStyle}>
          {formatProductLabel(item.sku_id, productNames, item.product_name)}
        </div>

        <div role="cell" style={cellStyle}>
          {item.category}
        </div>

        <div role="cell" style={cellStyle}>
          {formatWarehouseLabel(item.warehouse_id, warehouseNames)}
        </div>

        <div role="cell" style={cellStyle}>
          {item.quantity_on_hand}
        </div>

        <div role="cell" style={cellStyle}>
          {item.reorder_point}
        </div>

        <div role="cell" style={cellStyle}>
          {item.daysRemaining} days
        </div>

        <div role="cell" style={cellStyle}>
          {item.expectedOrderDate.toLocaleDateString("en-GB")}
        </div>

        <div
          role="cell"
          style={{
            ...cellStyle,
            color: item.needs_reorder ? colors.danger : colors.success,
            fontWeight: 600,
          }}
        >
          {item.needs_reorder ? "Low Stock" : "In Stock"}
        </div>
      </div>
    );
  }

  return (
    <Card className="w-full mt-2">
      <CardHeader>
        <CardTitle>Inventory Table</CardTitle>
      </CardHeader>
      <CardContent>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: space.md,
            marginBottom: space.md,
            flexWrap: "wrap",
          }}
        >
          <label
            htmlFor="inventory-search"
            style={{
              display: "block",
              marginBottom: space.sm,
              color: colors.textMuted,
              fontSize: "13px",
              fontWeight: 600,
            }}
          >
            Search inventory items by SKU or product name
          </label>
          <Input
            id="inventory-search"
            type="text"
            placeholder="Search SKU or product"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-[180px]"
            style={{ borderColor: colors.border }}
          />
          <label
            htmlFor="low-stock"
            style={{
              color: colors.textMuted,
              display: "flex",
              alignItems: "center",
              gap: space.sm,
            }}
          >
            <Checkbox
              id="low-stock"
              checked={showLowStock}
              onCheckedChange={(checked: boolean | "indeterminate") =>
                setShowLowStock(checked === true)
              }
              style={{
                border: `1px solid ${colors.border}`,
              }}
            />
            Show only low stock items
          </label>
        </div>

        <div
          role="region"
          aria-label="Inventory table, scrollable"
          tabIndex={0}
          style={{
            overflowX: "auto",
            border: `1px solid ${colors.border}`,
            borderRadius: radius.sm,
          }}
        >
          <div style={{ minWidth: 1410 }}>
            <div
              role="table"
              aria-label="Inventory items"
              style={{
                width: "100%",
                minWidth: 1410,
                borderCollapse: "collapse",
              }}
            >
              <div role="rowgroup">
                <div
                  role="row"
                  style={{
                    display: "grid",
                    gridTemplateColumns:
                      "100px 400px 120px 300px 100px 120px 130px 160px 120px",
                  }}
                >
                  {[
                    "SKU",
                    "Product",
                    "Category",
                    "Warehouse",
                    "Quantity",
                    "Reorder Point",
                    "Days Remaining",
                    "Expected Order Date",
                    "Status",
                  ].map((heading) => (
                    <div key={heading} role="columnheader" style={headerStyle}>
                      {heading}
                    </div>
                  ))}
                </div>
              </div>

              <List
                role="rowgroup"
                rowComponent={Row}
                rowCount={searchedInventory.length}
                rowHeight={52}
                rowProps={{ items: searchedInventory }}
                style={{
                  height: 400,
                  display: "block",
                }}
              />
            </div>
          </div>
        </div>

        {searchedInventory.length === 0 && (
          <div
            style={{
              padding: space.md,
              textAlign: "center",
              color: colors.textMuted,
            }}
          >
            SKU Number Not Available
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default memo(InventoryTable);
