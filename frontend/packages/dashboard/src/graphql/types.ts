import * as z from "zod";

export const zDashboardQueryData = z.object({
  dashboard: z.object({
    kpis: z.object({
      totalSkus: z.number(),
      totalUnits: z.number(),
      reorderItems: z.number(),
      alerts: z.number(),
    }),

    inventory: z.array(
      z.object({
        sku_id: z.string(),
        product_name: z.string(),
        category: z.string(),
        warehouse_id: z.string(),
        quantity_on_hand: z.number(),
        reorder_point: z.number(),
        needs_reorder: z.boolean(),
        avg_daily_demand: z.number(),
      }),
    ),

    forecast: z.array(
      z.object({
        date: z.string(),
        predicted: z.number(),
        lower_bound: z.number(),
        upper_bound: z.number(),
        actual: z.number().nullable().optional(),
      }),
    ),
    
    forecastAccuracy: z.array(
      z.object({
        date: z.string(),
        accuracy: z.number(),
        target: z.number(),
      }),
    ),
    inventoryHealth: z.array(
      z.object({
        warehouse_id: z.string(),
        total_skus: z.number(),
        low_stock_count: z.number(),
        out_of_stock_count: z.number(),
      }),
    ),
    supplierRisk: z.array(
      z.object({
        supplier: z.string(),
        risk_score: z.number(),
        confidence: z.number(),
        sentiment_breakdown: z.object({
          positive: z.number(),
          negative: z.number(),
          neutral: z.number(),
        }),
      }),
    ),
    shipmentStatus: z.object({
      total: z.number(),
      pending: z.number(),
      delivered: z.number(),
      in_transit: z.number(),
      delayed: z.number(),
      cancelled: z.number()
    }),
  }),
});

export type DashboardQueryData = z.infer<typeof zDashboardQueryData>;
