import { expect, test, type Page } from "@playwright/test";
import { alertEventFixtures } from "../src/test/fixtures/alertEventFixtures";
import type { AnalyticsEventEnvelope } from "../src/types/forecast";
import type { IncidentEvent } from "../src/types/incident";
import { supplierScorecardResponse } from "../src/mocks/supplierScorecardResponses";

const dashboardFixture = {
  kpis: {
    totalSkus: 100,
    totalUnits: 500,
    reorderItems: 5,
    alerts: 2,
  },
  inventory: [
    {
      sku_id: "SKU-000100",
      product_name: "Solis Whiteboard - Set of 4",
      category: "Office Furniture",
      warehouse_id: "WH-BLR-01",
      quantity_on_hand: 5,
      reorder_point: 40,
      needs_reorder: true,
      avg_daily_demand: 5,
    },
    {
      sku_id: "SKU-000276",
      product_name: "Brightline Gel Pen - Pack of 5",
      category: "Office Furniture",
      warehouse_id: "WH-BLR-01",
      quantity_on_hand: 5,
      reorder_point: 40,
      needs_reorder: true,
      avg_daily_demand: 5,
    },
    {
      sku_id: "SKU-000452",
      product_name: "Kestrel Wireless Mouse - Pack of 2",
      category: "Office Furniture",
      warehouse_id: "WH-BLR-01",
      quantity_on_hand: 5,
      reorder_point: 40,
      needs_reorder: true,
      avg_daily_demand: 5,
    },
  ],
  forecast: [],
  forecastAccuracy: [],
  inventoryHealth: [],
  supplierRisk: [],
  shipmentStatus: {
    total: 10,
    pending: 2,
    delivered: 5,
    in_transit: 2,
    delayed: 1,
    cancelled: 0,
  },
};

async function waitForMockWebSocket(page: Page) {
  await expect
    .poll(() =>
      page.evaluate(() => {
        const mockWindow = window as Window & {
          __pushAlert?: unknown;
        };

        return typeof mockWindow.__pushAlert === "function";
      }),
    )
    .toBe(true);
}

async function pushAlert(page: Page, event: AnalyticsEventEnvelope) {
  await page.evaluate((alert) => {
    const mockWindow = window as Window & {
      __pushAlert?: (event: AnalyticsEventEnvelope) => void;
    };

    if (!mockWindow.__pushAlert) {
      throw new Error("Mock WebSocket push hook is unavailable");
    }

    mockWindow.__pushAlert(alert);
  }, event);
}

async function pushIncident(page: Page, event: IncidentEvent) {
  await page.evaluate((incident) => {
    const mockWindow = window as Window & {
      __pushAlert?: (event: AnalyticsEventEnvelope) => void;
    };

    if (!mockWindow.__pushAlert) {
      throw new Error("Mock WebSocket push hook is unavailable");
    }

    mockWindow.__pushAlert(
      incident as unknown as AnalyticsEventEnvelope,
    );
  }, event);
}

function createIncidentEvent(
  payloadOverrides: Partial<IncidentEvent["payload"]> = {},
  eventOverrides: Partial<IncidentEvent> = {},
): IncidentEvent {
  return {
    event_id: "00000000-0000-4000-8000-000000000001",
    event_type: "anomaly.incident",
    event_version: 1,
    occurred_at: "2026-12-09T08:00:00.000Z",
    producer: "anomaly-detection-service",
    ...eventOverrides,
    payload: {
      incident_id: "INC-a1b2c3d4e5f6",
      sku_id: "SKU-000123",
      warehouse_id: "WH-BLR-01",
      type: "spike",
      state: "open",
      severity: "high",
      first_seen: "2026-12-05",
      last_seen: "2026-12-09",
      anomaly_count: 5,
      ...payloadOverrides,
    },
  };
}

async function dropWebSocket(page: Page) {
  await page.evaluate(() => {
    const mockWindow = window as Window & {
      __dropWebSocket?: () => void;
    };

    if (!mockWindow.__dropWebSocket) {
      throw new Error("Mock WebSocket drop hook is unavailable");
    }

    mockWindow.__dropWebSocket();
  });
}

test.beforeEach(async ({ context }) => {
  await context.addInitScript(() => {
    const payload = btoa(
      JSON.stringify({
        role: "ceo",
        exp: Math.floor(Date.now() / 1000) + 3600,
      }),
    )
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");

    sessionStorage.setItem(
      "dashboard_auth",
      JSON.stringify({
        access_token: `test.${payload}.signature`,
        refresh_token: "test-refresh-token",
        token_type: "bearer",
        role: "ceo",
      }),
    );
  });

  // Mock the dashboard GraphQL response.
  await context.route("**/graphql", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        data: {
          dashboard: dashboardFixture,
        },
      }),
    });
  });

  await context.route("**/api/v1/inventory/products**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          {
            sku_id: "SKU-000100",
            name: "Solis Whiteboard - Set of 4",
            category: "Office Furniture",
            unit_of_measure: "PCS",
          },
          {
            sku_id: "SKU-000276",
            name: "Brightline Gel Pen - Pack of 5",
            category: "Office Furniture",
            unit_of_measure: "PCS",
          },
          {
            sku_id: "SKU-000452",
            name: "Kestrel Wireless Mouse - Pack of 2",
            category: "Office Furniture",
            unit_of_measure: "PCS",
          },
        ],
        total: 3,
      }),
    });
  });

  await context.route("**/api/v1/inventory/warehouses**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          {
            warehouse_id: "WH-BLR-01",
            name: "Bengaluru DC",
            city: "Bangalore",
            state: "Karnataka",
            country: "India",
          },
        ],
        total: 1,
      }),
    });
  });
});

test("loads the dashboard using mocked API data", async ({ page }) => {
  await page.goto("/");

  await expect(
    page.getByRole("heading", { name: "Executive Dashboard" }),
  ).toBeVisible();

  await expect(
    page.getByRole("article", { name: "Order Fill Rate: 94.8%" }),
  ).toBeVisible();

  await expect(
    page.getByRole("article", { name: "Inventory Stockouts: 14" }),
  ).toBeVisible();

  await expect(
    page.getByRole("article", { name: "Open Purchase Orders: 42" }),
  ).toBeVisible();

  await expect(
    page.getByRole("article", { name: "On-Time Delivery: 92.4%" }),
  ).toBeVisible();
});

test("displays an alert pushed through the mocked WebSocket", async ({
  page,
}) => {
  await page.goto("/");
  await waitForMockWebSocket(page);

  await expect(page.getByText("Live updates paused")).toBeHidden();

  await pushAlert(page, alertEventFixtures.iot);

  await expect(
    page.getByRole("heading", { name: "Cold-Chain Anomaly" }),
  ).toBeVisible();
});

test("shows critical alerts before warning alerts with the correct badges", async ({
  page,
}) => {
  const warningEvent = {
    ...alertEventFixtures.eta,
    severity: "warning",
  } satisfies AnalyticsEventEnvelope;

  const criticalEvent = {
    ...alertEventFixtures.iot,
    severity: "critical",
  } satisfies AnalyticsEventEnvelope;

  await page.goto("/");
  await waitForMockWebSocket(page);

  await expect(page.getByText("Live updates paused")).toBeHidden();

  await pushAlert(page, warningEvent);
  await pushAlert(page, criticalEvent);

  const alertCards = page
    .getByRole("list", { name: "Live alerts list" })
    .getByRole("listitem");

  await expect(alertCards).toHaveCount(2);

  await expect(
    alertCards.nth(0).getByRole("heading", { name: "Cold-Chain Anomaly" }),
  ).toBeVisible();

  await expect(alertCards.nth(0).getByText("Critical")).toBeVisible();

  await expect(
    alertCards.nth(1).getByRole("heading", { name: "Shipment ETA Update" }),
  ).toBeVisible();

  await expect(alertCards.nth(1).getByText("Warning")).toBeVisible();
});

test("filters alerts by selected severity", async ({ page }) => {
  const warningEvent = {
    ...alertEventFixtures.eta,
    severity: "warning",
  } satisfies AnalyticsEventEnvelope;

  const criticalEvent = {
    ...alertEventFixtures.iot,
    severity: "critical",
  } satisfies AnalyticsEventEnvelope;

  await page.goto("/");
  await waitForMockWebSocket(page);

  await expect(page.getByText("Live updates paused")).toBeHidden();

  await pushAlert(page, warningEvent);
  await pushAlert(page, criticalEvent);

  const alertCards = page
    .getByRole("list", { name: "Live alerts list" })
    .getByRole("listitem");
  

  await expect(alertCards).toHaveCount(2);

  await page.getByRole("button", { name: "Critical", exact: true }).click();

  await expect(alertCards).toHaveCount(1);
  await expect(alertCards.getByText("Critical")).toBeVisible();
  await expect(
    alertCards.getByRole("heading", { name: "Cold-Chain Anomaly" }),
  ).toBeVisible();
});

test("opens alert details and closes with Escape", async ({ page }) => {
  const event = {
    ...alertEventFixtures.iot,
    severity: "critical",
  } satisfies AnalyticsEventEnvelope;

  await page.goto("/");
  await waitForMockWebSocket(page);

  await expect(page.getByText("Live updates paused")).toBeHidden();

  await pushAlert(page, event);

  const alertButton = page.getByRole("button", {
    name: /Cold-Chain Anomaly/,
  });

  await expect(alertButton).toBeVisible({ timeout: 10_000 });
  await alertButton.click();

  const dialog = page.getByRole("dialog");

  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Alert Details")).toBeVisible();
  await expect(dialog.getByText("iot.anomaly.detected")).toBeVisible();
  await expect(dialog.getByText(event.producer, { exact: true })).toBeVisible();

  await page.keyboard.press("Escape");

  await expect(dialog).toBeHidden();
});

test("displays product and warehouse names from mocked inventory APIs", async ({
  page,
}) => {
  await page.goto("/");

  await expect(
    page.getByRole("cell", {
      name: "Solis Whiteboard - Set of 4 (SKU-000100)",
    }),
  ).toBeVisible();

  await expect(
    page
      .getByRole("cell", {
        name: "Bengaluru DC (WH-BLR-01)",
      })
      .first(),
  ).toBeVisible();
});

test("falls back to product and warehouse IDs when names are missing", async ({
  page,
}) => {
  await page.route("**/api/v1/inventory/products**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          { sku_id: "SKU-000100" },
          { sku_id: "SKU-000276" },
          { sku_id: "SKU-000452" },
        ],
        total: 3,
      }),
    });
  });

  await page.route("**/api/v1/inventory/warehouses**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [{ warehouse_id: "WH-BLR-01" }],
        total: 1,
      }),
    });
  });

  await page.goto("/");

  await expect(
    page.getByRole("cell", { name: "SKU-000100", exact: true }),
  ).toBeVisible();

  await expect(
    page.getByRole("cell", { name: "WH-BLR-01", exact: true }).first(),
  ).toBeVisible();
});

test("sorts supplier risk scores and shows Not tracked for missing on-time delivery", async ({
  page,
}) => {
  const suppliers = supplierScorecardResponse;

  await page.route(
    "**/api/v1/inventory/suppliers/performance",
    async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          suppliers.map((supplier) => ({
            supplier_id: supplier.supplier_id,
            supplier_name: supplier.supplier_name,
            received_po_count: 10,
            on_time_po_count: 8,
            on_time_delivery_percent: supplier.on_time_delivery_percent,
            total_po_count: 10,
            open_po_count: 0,
            late_po_count: 2,
            cancelled_po_count: 0,
            unverified_po_count: 0,
          })),
        ),
      });
    },
  );

  await page.route("**/api/v1/suppliers/*/risk-score", async (route) => {
    const supplierId = new URL(route.request().url()).pathname
      .split("/")
      .at(-2);

    const supplier = suppliers.find((item) => item.supplier_id === supplierId);

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(supplier?.risk),
    });
  });

  await page.goto("/suppliers");

  const rows = page.locator("tbody tr");

  await expect(rows.first()).toContainText("SUP-00007");
  await expect(rows.nth(1)).toContainText("SUP-00023");
  await expect(rows.nth(2)).toContainText("SUP-00022");

  await expect(rows.filter({ hasText: "SUP-00023" })).toContainText(
    "Not tracked",
  );

  await page
    .getByRole("button", {
      name: /Risk score, currently sorted descending/i,
    })
    .click();

  await expect(rows.nth(0)).toContainText("SUP-00019");
  await expect(rows.nth(1)).toContainText("SUP-00022");
  await expect(rows.nth(2)).toContainText("SUP-00007");
  await expect(rows.nth(3)).toContainText("SUP-00023");
  await expect(rows.nth(4)).toContainText("SUP-00021");
});

test("shows an error state when the supplier performance API returns 500", async ({
  page,
}) => {
  await page.route(
    "**/api/v1/inventory/suppliers/performance",
    async (route) => {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Internal Server Error" }),
      });
    },
  );

  await page.goto("/suppliers");

  const error = page.getByRole("alert");

  await expect(error).toBeVisible();
  await expect(error).toContainText("The service is temporarily unavailable.");
  await expect(error.getByRole("button", { name: "Retry" })).toBeVisible();
  await expect(page.locator("tbody")).toHaveCount(0);
});

test("reconnects after the mocked WebSocket connection drops", async ({
  page,
}) => {
  await page.goto("/");
  await waitForMockWebSocket(page);

  await expect(page.getByText("Live updates paused")).toBeHidden();

  await dropWebSocket(page);

  await expect(page.getByText("Live updates paused")).toBeVisible();
  await expect(page.getByText("Live updates paused")).toBeHidden();

  await pushAlert(page, alertEventFixtures.iot);

  await expect(
    page.getByRole("button", { name: /Cold-Chain Anomaly/ }),
  ).toBeVisible();
});

test("handles 10,000 alerts and a 50 messages/sec stream for 30 seconds", async ({
  page,
}) => {

  const performanceTemplate = {
    ...alertEventFixtures.iot,
    severity: "warning",
  } satisfies AnalyticsEventEnvelope;
  test.setTimeout(90_000);

  await page.goto("/");
  await waitForMockWebSocket(page);
  await expect(page.getByText("Live updates paused")).toBeHidden();

  await page.evaluate(
    ({ template, count }) => {
      const mockWindow = window as Window & {
        __pushAlert?: (event: AnalyticsEventEnvelope) => void;
      };

      if (!mockWindow.__pushAlert) {
        throw new Error("Mock WebSocket push hook is unavailable");
      }

      for (let index = 0; index < count; index += 1) {
        mockWindow.__pushAlert({
          ...template,
          event_id: `00000000-0000-4000-8000-${index
            .toString(16)
            .padStart(12, "0")}`,
          occurred_at: new Date(Date.now() + index).toISOString(),
          payload: {
            ...template.payload,
            episode_id: `C4-PERF-${index}`,
            sensor_id: `C4-SENSOR-${index}`,
          },
        });
      }
    },
    {
      template: performanceTemplate,
      count: 10_000,
    },
  );

  // Wait until the dashboard has retained all 10,000 alerts.
  await expect(
    page.getByRole("list", { name: "Live alerts list" }),
  ).toBeVisible({ timeout: 30_000 });

  await expect(
    page.getByText("Showing 10,000 of 10,000 alerts"),
  ).toBeVisible();

  const alertRows = page
    .getByRole("list", { name: "Live alerts list" })
    .getByRole("listitem");

  const renderedRows = await alertRows.count();

  expect(renderedRows).toBeGreaterThan(0);
  expect(renderedRows).toBeLessThan(10);

  await page.evaluate((template) => {
    if (!PerformanceObserver.supportedEntryTypes.includes("event")) {
      throw new Error("Event Timing API is unavailable in this browser");
    }

    const mockWindow = window as Window & {
      __pushAlert?: (event: AnalyticsEventEnvelope) => void;
      __c4Performance?: {
        sent: number;
        inputDelays: number[];
        startedAt: number;
        observer: PerformanceObserver;
        frameId: number;
      };
    };

    if (!mockWindow.__pushAlert) {
      throw new Error("Mock WebSocket push hook is unavailable");
    }

    const inputDelays: number[] = [];

    const observer = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        if (
          entry.name === "pointerdown" ||
          entry.name === "click" ||
          entry.name === "keydown"
        ) {
          const timing = entry as PerformanceEventTiming;
          inputDelays.push(timing.processingStart - timing.startTime);
        }
      }
    });

    observer.observe({
      type: "event",
      durationThreshold: 16,
    } as PerformanceObserverInit);

    const performanceState = {
      sent: 0,
      inputDelays,
      startedAt: performance.now(),
      observer,
      frameId: 0,
    };

    const createEvent = (index: number): AnalyticsEventEnvelope => ({
      ...template,
      event_id: `00000000-0000-4000-8000-${index
        .toString(16)
        .padStart(12, "0")}`,
      occurred_at: new Date(Date.now() + index).toISOString(),
      payload: {
        ...template.payload,
        episode_id: `C4-STREAM-${index}`,
        sensor_id: `C4-STREAM-SENSOR-${index}`,
      },
    });

    let lastFrameAt = performance.now();
    let accumulatedTime = 0;

    const sendFrame = (now: number) => {
      accumulatedTime += now - lastFrameAt;
      lastFrameAt = now;

      while (accumulatedTime >= 20) {
        const index = 10_000 + performanceState.sent;

        mockWindow.__pushAlert?.(createEvent(index));
        performanceState.sent += 1;
        accumulatedTime -= 20;
      }

      performanceState.frameId = window.requestAnimationFrame(sendFrame);
    };

    mockWindow.__c4Performance = performanceState;
    performanceState.frameId = window.requestAnimationFrame(sendFrame);
  }, performanceTemplate);

  await page.waitForTimeout(15_000);

  await page.getByRole("button", { name: /warning/i }).click();

  await expect(alertRows.first()).toBeVisible();

  const warningRows = await alertRows.count();

  expect(warningRows).toBeGreaterThan(0);
  expect(warningRows).toBeLessThan(10);

  await page.waitForTimeout(15_000);

  const results = await page.evaluate(() => {
    const mockWindow = window as Window & {
      __c4Performance?: {
        sent: number;
        inputDelays: number[];
        startedAt: number;
        observer: PerformanceObserver;
        frameId: number;
      };
    };

    const performanceState = mockWindow.__c4Performance;

    if (!performanceState) {
      throw new Error("Performance measurement was not initialized");
    }

    window.cancelAnimationFrame(performanceState.frameId);
    performanceState.observer.disconnect();

    return {
      sent: performanceState.sent,
      elapsedMs: performance.now() - performanceState.startedAt,
      inputDelays: performanceState.inputDelays,
    };
  });

  const maxInputDelay = Math.max(0, ...results.inputDelays);

  expect(results.elapsedMs).toBeGreaterThanOrEqual(29_000);
  expect(results.sent).toBeGreaterThanOrEqual(1_500);
  expect(results.inputDelays.length).toBeGreaterThan(0);
  expect(maxInputDelay).toBeLessThan(100);

  await expect(
    page.getByText(
      /Showing[\s\S]*of[\s\S]*alerts|[\s\S]*में से[\s\S]*अलर्ट दिखाए जा रहे हैं/,
    ),
  ).toBeVisible();

  await expect(
    page.getByText("Showing 10,000 of 10,000 alerts"),
  ).toBeVisible();

  expect(await alertRows.count()).toBeLessThan(10);
});

test("creates an incident and updates the same row through WebSocket", async ({
  page,
}) => {
  await page.goto("/");
  await waitForMockWebSocket(page);

  await expect(page.getByText("Live updates paused")).toBeHidden();

  await page.getByRole("link", { name: "Anomaly Incidents" }).click();

  await expect(page).toHaveURL(/\/incidents$/);

  const firstEvent = createIncidentEvent();

  await pushIncident(page, firstEvent);

  const incidentRow = page
    .getByRole("row")
    .filter({ hasText: firstEvent.payload.incident_id });

  await expect(incidentRow).toHaveCount(1);
  await expect(incidentRow).toContainText("SKU-000123");
  await expect(incidentRow).toContainText("Bengaluru DC");
  await expect(incidentRow).toContainText("Open");
  await expect(incidentRow).toContainText("5");

  const updateEvent = createIncidentEvent(
    {
      state: "updated",
      anomaly_count: 6,
      last_seen: "2026-12-10",
    },
    {
      event_id: "00000000-0000-4000-8000-000000000101",
      occurred_at: "2026-12-09T08:10:00.000Z",
    },
  );

  await pushIncident(page, updateEvent);

  await expect(incidentRow).toHaveCount(1);
  await expect(incidentRow).toContainText("Updated");
  await expect(incidentRow).toContainText("6");
});

test("shares an alert deep link between two browser pages", async ({
  page,
  context,
}) => {
  const event = {
    ...alertEventFixtures.iot,
    severity: "critical",
  } satisfies AnalyticsEventEnvelope;

  await page.goto("/");
  await waitForMockWebSocket(page);
  await expect(page.getByText("Live updates paused")).toBeHidden();

  await pushAlert(page, event);

  const alertButton = page.getByRole("button", {
    name: /Cold-Chain Anomaly/,
  });

  await expect(alertButton).toBeVisible();
  await alertButton.click();
  await expect(page.getByRole("dialog")).toBeVisible();

  const sharedUrl = page.url();
  const sharedAlertId = new URL(sharedUrl).searchParams.get("alert");

  expect(sharedAlertId).toBeTruthy();
  const secondPage = await context.newPage();

  try {
    await secondPage.goto(sharedUrl);
    await waitForMockWebSocket(secondPage);
    await expect(secondPage.getByText("Live updates paused")).toBeHidden();

    await pushAlert(secondPage, event);

    expect(
      new URL(secondPage.url()).searchParams.get("alert"),
    ).toBe(sharedAlertId);

    await expect(secondPage.getByRole("dialog")).toBeVisible();
    await expect(
      secondPage.getByRole("dialog").getByText("Alert Details"),
    ).toBeVisible();
  } finally {
    await secondPage.close();
  }
});
