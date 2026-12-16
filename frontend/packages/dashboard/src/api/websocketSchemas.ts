import { z } from "zod";
import {
  zIncidentId,
  zIncidentState,
  zSeverity,
  zSkuId,
  zWarehouseId,
} from "./generated/anomaly-detection/zod.gen";

const uuidV4 = z.string().regex(
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
);

const eventVersionSchema = z.union([
  z.literal(1),
  z.literal("1"),
  z.literal("1.0"),
]);

// Standard analytics event envelope.
export const zAnalyticsEventEnvelope = z
  .object({
    event_id: uuidV4,
    event_type: z.string().min(1),
    event_version: eventVersionSchema,
    occurred_at: z.iso.datetime({ offset: true }),
    producer: z.string().min(1),
    severity: z.string().optional(),
    payload: z.record(z.string(), z.unknown()),
    trace_id: z.string().nullable().optional(),
  })
  .passthrough();

// Inventory updates sent directly over the WebSocket.
export const zInventoryItem = z
  .object({
    sku_id: z.string(),
    product_name: z.string(),
    category: z.string(),
    warehouse_id: z.string(),
    quantity_on_hand: z.number(),
    reorder_point: z.number(),
    needs_reorder: z.boolean(),
    avg_daily_demand: z.number(),
  })
  .passthrough();

export const zInventoryUpdate = z
  .object({
    type: z.literal("inventory_update"),
    item: zInventoryItem,
  })
  .passthrough();

// Incident payload used by the Anomaly Detector WebSocket event.
// Extra fields are accepted for forward compatibility.
const zAnomalyIncidentPayload = z
  .object({
    incident_id: zIncidentId,
    type: z.string().min(1),
    state: zIncidentState,
    severity: zSeverity,
    first_seen: z.iso.date(),
    last_seen: z.iso.date(),
    anomaly_count: z.int().gte(1),

    sku_id: zSkuId.optional(),
    warehouse_id: zWarehouseId.optional(),

    scope: z.enum(["carrier", "lane", "warehouse", "category"]).optional(),
    carrier: z.string().min(1).max(64).optional(),
    origin_city: z.string().min(1).max(64).optional(),
    category: z.string().min(1).max(64).optional(),

    direction: z.enum(["spike", "drop"]).optional(),
    classification: z.enum(["data_issue", "business_event"]).optional(),
    member_count: z.int().gte(0).optional(),
  })
  .passthrough()
  .superRefine((payload, context) => {
    if (payload.last_seen < payload.first_seen) {
      context.addIssue({
        code: "custom",
        path: ["last_seen"],
        message: "last_seen must not be earlier than first_seen",
      });
    }

    if (payload.type === "spike" || payload.type === "drop") {
      if (!payload.sku_id) {
        context.addIssue({
          code: "custom",
          path: ["sku_id"],
          message: "sku_id is required for sales incidents",
        });
      }

      if (!payload.warehouse_id) {
        context.addIssue({
          code: "custom",
          path: ["warehouse_id"],
          message: "warehouse_id is required for sales incidents",
        });
      }
    }

    if (payload.type === "shipment_delay") {
      if (payload.scope !== "carrier" && payload.scope !== "lane") {
        context.addIssue({
          code: "custom",
          path: ["scope"],
          message: "shipment_delay requires carrier or lane scope",
        });
      }

      if (payload.scope === "carrier" && !payload.carrier) {
        context.addIssue({
          code: "custom",
          path: ["carrier"],
          message: "carrier is required for carrier scope",
        });
      }

      if (payload.scope === "lane") {
        if (!payload.origin_city) {
          context.addIssue({
            code: "custom",
            path: ["origin_city"],
            message: "origin_city is required for lane scope",
          });
        }

        if (!payload.warehouse_id) {
          context.addIssue({
            code: "custom",
            path: ["warehouse_id"],
            message: "warehouse_id is required for lane scope",
          });
        }
      }
    }

    if (payload.type === "systemic") {
      if (payload.scope !== "warehouse" && payload.scope !== "category") {
        context.addIssue({
          code: "custom",
          path: ["scope"],
          message: "systemic requires warehouse or category scope",
        });
      }

      if (payload.scope === "warehouse" && !payload.warehouse_id) {
        context.addIssue({
          code: "custom",
          path: ["warehouse_id"],
          message: "warehouse_id is required for warehouse scope",
        });
      }

      if (payload.scope === "category" && !payload.category) {
        context.addIssue({
          code: "custom",
          path: ["category"],
          message: "category is required for category scope",
        });
      }

      if (!payload.direction) {
        context.addIssue({
          code: "custom",
          path: ["direction"],
          message: "direction is required for systemic incidents",
        });
      }

      if (!payload.classification) {
        context.addIssue({
          code: "custom",
          path: ["classification"],
          message: "classification is required for systemic incidents",
        });
      }

      if (payload.member_count === undefined) {
        context.addIssue({
          code: "custom",
          path: ["member_count"],
          message: "member_count is required for systemic incidents",
        });
      }
    }
  });

export const zAnomalyIncidentEvent = z
  .object({
    event_id: uuidV4,
    event_type: z.literal("anomaly.incident"),
    event_version: z.literal(1),
    occurred_at: z.iso.datetime({ offset: true }),
    producer: z.literal("anomaly-detection-service"),
    payload: zAnomalyIncidentPayload,
  })
  .passthrough();


export type ValidatedAnalyticsEvent = Pick<
  z.infer<typeof zAnalyticsEventEnvelope>,
  | "event_id"
  | "event_type"
  | "event_version"
  | "occurred_at"
  | "producer"
  | "severity"
  | "payload"
  | "trace_id"
>;

export type ValidatedInventoryItem = Pick<
  z.infer<typeof zInventoryItem>,
  | "sku_id"
  | "product_name"
  | "category"
  | "warehouse_id"
  | "quantity_on_hand"
  | "reorder_point"
  | "needs_reorder"
  | "avg_daily_demand"
>;

export type ValidatedInventoryUpdate = {
  type: "inventory_update";
  item: ValidatedInventoryItem;
};

export type ValidatedAnomalyIncidentPayload = Pick<
  z.infer<typeof zAnomalyIncidentPayload>,
  | "incident_id"
  | "type"
  | "state"
  | "severity"
  | "first_seen"
  | "last_seen"
  | "anomaly_count"
  | "sku_id"
  | "warehouse_id"
  | "scope"
  | "carrier"
  | "origin_city"
  | "category"
  | "direction"
  | "classification"
  | "member_count"
>;

export type ValidatedAnomalyIncidentEvent = {
  event_id: string;
  event_type: "anomaly.incident";
  event_version: 1;
  occurred_at: string;
  producer: "anomaly-detection-service";
  payload: ValidatedAnomalyIncidentPayload;
};

