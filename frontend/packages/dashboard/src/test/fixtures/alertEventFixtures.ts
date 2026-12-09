import type { AnalyticsEventEnvelope } from "../../types/forecast";

export const alertEventFixtures = {
  eta: {
    event_id: "8b2e4c17-5d3a-4f69-b8e1-0a7c9d2f6e45",
    event_type: "eta.shipment.predicted",
    event_version: 1,
    occurred_at: "2026-10-15T06:31:05Z",
    producer: "eta-prediction",
    payload: {
      shipment_id: "SHP-2026-000077",
      po_number: "PO-2026-000123",
      eta_days: 5.2,
      confidence_low: 4.1,
      confidence_high: 7.3,
      model_version: "eta_pipeline/3",
      predicted_at: "2026-10-15T06:31:04Z",
      planned_delivery_date: "2026-10-20",
      predicted_delay_days: 0,
      top_features: [
        { feature: "distance_km", shap_value: 1.84 },
        { feature: "total_weight_kg", shap_value: 0.42 },
        { feature: "purchase_month", shap_value: -0.31 },
      ],
    },
  },

  iot: {
    event_id: "3f6c1d2e-8a4b-4c7e-9b1a-5d2e7f0a9c31",
    event_type: "iot.anomaly.detected",
    producer: "anomaly-detection-service",
    occurred_at: "2026-10-15T10:46:12.418532+00:00",
    event_version: 1,
    trace_id: null,
    payload: {
      episode_id: "WH-BLR-01-S1|2026-10-15T10:05:00+00:00",
      sensor_id: "WH-BLR-01-S1",
      warehouse_id: "WH-BLR-01",
      severity: "high",
      message:
        "Temperature unusually high at WH-BLR-01 (sensor WH-BLR-01-S1): 6 abnormal readings between 10:05 and 10:30 UTC.",
      window_start: "2026-10-15T10:05:00+00:00",
      window_end: "2026-10-15T10:30:00+00:00",
      first_flag_time: "2026-10-15T10:05:00+00:00",
      confirmed_time: "2026-10-15T10:05:00+00:00",
      peak_time: "2026-10-15T10:20:00+00:00",
      peak_score: 0.0825,
      threshold: -0.0782,
      n_flagged: 6,
      severe: true,
      closed_by: "quiet",
      top_features: [
        {
          feature: "temperature",
          contribution: 0.8412,
          shap_value: 0.071234,
          direction: "high",
        },
        {
          feature: "power",
          contribution: 0.1201,
          shap_value: 0.01017,
          direction: "high",
        },
        {
          feature: "humidity",
          contribution: 0.0387,
          shap_value: 0.003277,
          direction: "high",
        },
      ],
      model_version: "stream-1.0",
    },
  },

  supplierrisk: {
    event_id: "3f6c2a1e-8b4d-4c7a-9e2f-5d1b0a7c6e43",
    event_type: "supplierrisk.score.changed",
    event_version: 1,
    occurred_at: "2026-10-15T10:30:00+00:00",
    producer: "supplier-risk-service",
    payload: {
      supplier: "Unity Manufacturing GmbH",
      supplier_id: "SUP-00019",
      previous_tier: "medium",
      new_tier: "high",
      risk_score: 78.5,
      supporting_articles: [
        {
          headline:
            "Regulators launch an investigation into supplier accounting practices.",
          date: "2026-10-14",
          score: 65.0,
        },
        {
          headline:
            "Supplier reports insolvency proceedings at its main plant.",
          date: "2026-10-13",
          score: 72.0,
        },
      ],
      evidence_count: 2,
      explanation:
        "Supplier 'Unity Manufacturing GmbH' (SUP-00019) risk tier transitioned from 'medium' to 'high' with accepted score 78.50 backed by 2 supporting article(s).",
    },
  },

  forecastBatch: {
    event_id: "9a38f712-4011-48e0-bb15-381029c77154",
    event_type: "forecast.batch.completed",
    event_version: 1,
    occurred_at: "2026-10-15T06:15:30Z",
    producer: "demand-forecast-service",
    payload: {
      run_id: "BATCH-20261015-01",
      model_version: "demand_forecast/4",
      granularity: "daily",
      sku_count: 500,
      warehouse_count: 6,
      horizon: 30,
      completed_at: "2026-10-15T06:15:28Z",
      status: "SUCCESS",
      metrics: {
        mape: 0.118,
        wape: 0.094,
        rmse: 24.5,
      },
      duration_seconds: 142.6,
      destination_mart: "clickhouse.demand_forecast_history",
      message:
        "Daily demand forecast BATCH-20261015-01 completed for 500 SKUs across 6 warehouses (MAPE 11.8%).",
    },
  },

  salesAnomaly: {
    event_id: "7c1e4a52-6d3b-4f08-a9e1-2b5d8c0f4e17",
    event_type: "anomaly.sales.detected",
    event_version: 1,
    occurred_at: "2026-11-17T03:20:41.205318+00:00",
    producer: "anomaly-detection-service",
    payload: {
      sku_id: "SKU-000123",
      warehouse_id: "WH-BLR-01",
      date: "2026-11-14",
      expected_quantity: 52.0,
      actual_quantity: 0.0,
      score: -3.1,
      severity: "high",
      cause: "stockout_driven",
    },
  },

  goodsReceived: {
    event_id: "b7c8d9e0-f1a2-4b3c-8d5e-6f7a8b9c0d1e",
    event_type: "inventory.goods.received",
    event_version: 1,
    occurred_at: "2026-10-15T14:15:00Z",
    producer: "inventory-service",
    trace_id: "trace-b7c8d9e0-f1a2-4b3c-8d5e-6f7a8b9c0d1e",
    payload: {
      receipt_id: "GR-2026-000077",
      po_id: "PO-2026-000123",
      po_number: "PO-2026-000123",
      supplier_id: "SUP-00045",
      warehouse_id: "WH-BLR-01",
      received_by: "warehouse.manager@company.com",
      received_at: "2026-10-15T14:15:00Z",
      status: "received",
      notes: "Full shipment received in good condition",
      items: [
        {
          sku_id: "SKU-000123",
          quantity_received: 100,
          unit_cost: 450.0,
        },
      ],
    },
  },

  poApproved: {
    event_id: "a4b6c8d0-e2f4-4a6b-8c0d-1e3f5a7b9c1d",
    event_type: "inventory.po.approved",
    event_version: 1,
    occurred_at: "2026-10-15T10:30:00Z",
    producer: "inventory-service",
    trace_id: "trace-4a6b8c0d-1e3f-4a6b-8c0d-1e3f5a7b9c1d",
    payload: {
      po_id: "PO-2026-000123",
      po_number: "PO-2026-000123",
      supplier_id: "SUP-00045",
      warehouse_id: "WH-BLR-01",
      approval_status: "approved",
      approved_by: "7",
      approved_at: "2026-10-15T10:30:00Z",
      total_amount: 45000.0,
      currency: "INR",
      lines: [
        {
          line_number: 1,
          sku_id: "SKU-000123",
          quantity: 100,
          unit_cost: 450.0,
          expected_cost: 45000.0,
        },
      ],
    },
  },

  transferRecommended: {
    event_id: "b5c7d9e1-f3a5-4b7c-9d1e-2f4a6b8c0d2e",
    event_type: "inventory.transfer.recommended",
    event_version: 1,
    occurred_at: "2026-11-24T12:00:00Z",
    producer: "inventory-service",
    trace_id: "trace-b5c7d9e1-f3a5-4b7c-9d1e-2f4a6b8c0d2e",
    payload: {
      sku_id: "SKU-000123",
      source_warehouse_id: "WH-BOM-01",
      destination_warehouse_id: "WH-BLR-01",
      transfer_quantity: 50,
      transfer_lead_time_days: 2,
      transfer_cost: 250.0,
      po_lead_time_days: 7,
      po_cost: 1000.0,
      cost_savings: 750.0,
      reason:
        "Transfer arrives 5 days faster than PO (2 vs 7 days) and costs 250.0 (25.0% of PO cost 1000.0)",
    },
  },

  complianceStatusChanged: {
    event_id: "f47ac10b-58cc-4372-a567-0e02b2c3d479",
    event_type: "compliance.supplier.status_changed",
    event_version: 1,
    occurred_at: "2026-10-16T12:13:00Z",
    producer: "compliance-service",
    payload: {
      supplier_name: "Acme Logistics Pvt Ltd",
      country: "IN",
      old_status: "CLEAR",
      new_status: "BLOCK",
      matched_list: ["OFAC-SDN"],
      reason: "Matched against updated global sanctions list.",
      screening_run_id: "9f2a1c3e-7b4d-4e21-9a0a-1234567890ab",
    },
  },

  poAcknowledged: {
    event_id: "8f6e9c42-7f6c-4b7a-9b6e-123456789abc",
    event_type: "supplierportal.po.acknowledged",
    event_version: 1,
    occurred_at: "2026-10-15T06:00:00Z",
    producer: "supplier-portal",
    payload: {
      po_number: "PO-2026-000123",
      supplier_id: "SUP-00045",
      acknowledged_at: "2026-10-15T06:00:00Z",
    },
  },

  shipmentDispatched: {
    event_id: "f3a19d62-7c84-4b1e-9a56-2d7e8c4f0b13",
    event_type: "supplierportal.shipment.dispatched",
    event_version: 1,
    occurred_at: "2026-10-15T06:30:00Z",
    producer: "supplier-portal",
    payload: {
      shipment_id: "SHP-2026-000077",
      po_number: "PO-2026-000123",
      supplier_id: "SUP-00045",
      origin: "Supplier Warehouse, Bengaluru",
      destination_warehouse: "WH-BLR-01",
      carrier: "BlueDart",
      dispatched_at: "2026-10-15T06:30:00Z",
      planned_delivery_date: "2026-10-20",
    },
  },

  anomalyIncident: {
    event_id: "b8d2f6a1-5c34-4e9a-8f17-3a6c9e0d2b45",
    event_type: "anomaly.incident",
    event_version: 1,
    occurred_at: "2026-11-18T03:20:44.512903+00:00",
    producer: "anomaly-detection-service",
    payload: {
      incident_id: "INC-3fa91c07d2b4",
      sku_id: "SKU-000123",
      warehouse_id: "WH-BLR-01",
      type: "drop",
      state: "updated",
      severity: "high",
      first_seen: "2026-11-14",
      last_seen: "2026-11-17",
      anomaly_count: 4,
    },
  },

  inventoryStockLow: {
    "event_id": "c7e9f1a3-b5d7-4c9e-8f1a-3b5d7f9a1c3e",
    "event_type": "inventory.stock.low",
    "event_version": 1,
    "occurred_at": "2026-11-28T09:15:00Z",
    "producer": "inventory-service",
    "payload": {
      "sku_id": "SKU-000123",
      "warehouse_id": "WH-BLR-01",
      "quantity_on_hand": 18,
      "reorder_point": 45,
      "safety_stock": 15,
      "avg_daily_demand": 6.0
    },
  },

} satisfies Record<string, AnalyticsEventEnvelope>;
