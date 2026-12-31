import { act, fireEvent, render, screen } from "@testing-library/react";
import i18n from "../i18n";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import AlertsPanel from "../components/AlertsPanel";
import { ALERT_ANNOUNCE_CLEAR_MS, ALERT_ANNOUNCE_THROTTLE_MS } from "../config/alerts";
import type { AlertMessage } from "../types/forecast";

vi.mock("../components/Skeleton", () => ({
  default: ({ width, height }: { width: string; height: number }) => (
    <div data-testid="skeleton">
      {width}-{height}
    </div>
  ),
}));

const alert: AlertMessage = {
  id: "alert-1",
  type: "low-stock",
  severity: "warning",
  message: "Product ABC is running low.",
  timestamp: "2026-09-10T10:30:00.000Z",
};

const defaultProps = {
  alerts: [alert],
  connected: true,
  isConnecting: false,
  failed: false,
  onRemove: vi.fn(),
};

function getMockAlert(): AlertMessage {
  return {
    id: "test-alert-1",
    type: "low-stock",
    severity: "warning",
    title: "Low Stock Item Alert",
    message: "Stock is running low for SKU-000123 at WH-BLR-01.",
    timestamp: "2026-11-16T10:30:00.000Z",
    eventType: "inventory.stock.low",
    producer: "inventory-service",
    eventVersion: "1.0",
    payload: {
      sku_id: "SKU-000123",
      warehouse_id: "WH-BLR-01",
      quantity_on_hand: 35,
      reorder_point: 15,
    },
  };
}

describe("AlertsPanel", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", window.location.pathname);
  });

  it("shows loading skeleton while connecting", () => {
    render(<AlertsPanel {...defaultProps} isConnecting={true} alerts={[]} />);

    expect(screen.getAllByTestId("skeleton")).toHaveLength(5);
  });

  it.each([
    ["en", "SUCCESS", "Success"],
    ["en", "PARTIAL", "Partially completed"],
    ["hi", "SUCCESS", "सफल"],
    ["hi", "PARTIAL", "आंशिक रूप से पूरा हुआ"],
  ])("translates forecast status in %s for %s", async (language, status, expected) => {
    const forecastAlert: AlertMessage = {
      ...alert,
      type: "forecast-batch-completed",
      eventType: "forecast.batch.completed",
      payload: { run_id: "BATCH-20261015-01", status },
    };

    try {
      await act(async () => {
        await i18n.changeLanguage(language);
      });

      render(<AlertsPanel {...defaultProps} alerts={[forecastAlert]} />);

      const message = screen.getByText(/BATCH-20261015-01/);
      expect(message).toHaveTextContent(expected);
      expect(message).not.toHaveTextContent(status);
    } finally {
      await act(async () => {
        await i18n.changeLanguage("en");
      });
    }
  });

  it("shows connected status", () => {
    render(<AlertsPanel {...defaultProps} />);

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("shows disconnected status", () => {
    render(<AlertsPanel {...defaultProps} connected={false} />);

    expect(screen.getByText("Disconnected")).toBeInTheDocument();
  });

  it("shows live updates paused when disconnected and not connecting", () => {
    render(
      <AlertsPanel
        {...defaultProps}
        connected={false}
        isConnecting={false}
      />,
    );

    expect(screen.getByText("Live updates paused")).toBeInTheDocument();
  });

  it("shows connecting status", () => {
    render(<AlertsPanel {...defaultProps} isConnecting={true} alerts={[]} />);

    expect(screen.getAllByTestId("skeleton")).toHaveLength(5);
  });

  it("shows failed connection message", () => {
    render(<AlertsPanel {...defaultProps} failed={true} alerts={[]} />);

    expect(
      screen.getByText("Unable to connect to the alerts service."),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Connection failed after multiple retry attempts."),
    ).toBeInTheDocument();
  });

  it("shows no alerts message when alerts are empty", () => {
    render(<AlertsPanel {...defaultProps} alerts={[]} />);

    expect(screen.getByText("No Alerts Available.")).toBeInTheDocument();
  });

  it("shows a low stock alert", () => {
    render(<AlertsPanel {...defaultProps} />);

    expect(screen.getByText("Low Stock Item Alert")).toBeInTheDocument();

    expect(screen.getByText("Product ABC is running low.")).toBeInTheDocument();
  });

  it("formats low-stock quantity and reorder point using Indian grouping", () => {
    const stockAlert: AlertMessage = {
      ...getMockAlert(),
      payload: {
        sku_id: "SKU-000123",
        warehouse_id: "WH-BLR-01",
        quantity_on_hand: 125000,
        reorder_point: 25000,
      },
    };

    render(<AlertsPanel {...defaultProps} alerts={[stockAlert]} />);

    const alertButton = screen.getByRole("button", {
      name: /press enter to view details/i,
    });

    expect(alertButton).toHaveTextContent(/1,25,000.*25,000/);
  });

  it("formats numeric payload values in the alert details drawer", () => {
    const stockAlert: AlertMessage = {
      ...getMockAlert(),
      payload: {
        ...getMockAlert().payload,
        quantity_on_hand: 125000,
      },
    };

    render(<AlertsPanel {...defaultProps} alerts={[stockAlert]} />);

    fireEvent.click(
      screen.getByRole("button", {
        name: /press enter to view details/i,
      }),
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("1,25,000")).toBeInTheDocument();
  });

  it("translates live WebSocket alert titles and messages into Hindi", async () => {
    try {
      await act(async () => {
        await i18n.changeLanguage("hi");
      });

      const liveAlert = getMockAlert();

      render(
        <AlertsPanel
          {...defaultProps}
          alerts={[liveAlert]}
          productNames={{ "SKU-000123": "Product ABC" }}
          warehouseNames={{ "WH-BLR-01": "Bengaluru Warehouse" }}
        />,
      );

      expect(
        screen.getByText(i18n.t("alerts.titles.lowStock")),
      ).toBeInTheDocument();

      expect(
        screen.getByText(
          /Bengaluru Warehouse में Product ABC \(SKU-000123\) का स्टॉक 35 यूनिट है/,
        ),
      ).toBeInTheDocument();

      expect(
        screen.queryByText("Low Stock Item Alert"),
      ).not.toBeInTheDocument();
    } finally {
      await act(async () => {
        await i18n.changeLanguage("en");
      });
    }
  });

  it("preserves anomaly producer messages", () => {
    const anomalyAlert: AlertMessage = {
      ...getMockAlert(),
      id: "anomaly-1",
      type: "cold-chain-anomaly",
      eventType: "iot.anomaly.detected",
      message:
        "Temperature unusually high at WH-BLR-01: 6 abnormal readings.",
      payload: {
        warehouse_id: "WH-BLR-01",
        message:
          "Temperature unusually high at WH-BLR-01: 6 abnormal readings.",
      },
    };

    render(<AlertsPanel {...defaultProps} alerts={[anomalyAlert]} />);

    expect(
      screen.getByText(
        /Temperature unusually high at WH-BLR-01: 6 abnormal readings/,
      ),
    ).toBeInTheDocument();
  });

  it("preserves supplier risk explanations", () => {
    const supplierAlert: AlertMessage = {
      ...getMockAlert(),
      id: "supplier-1",
      type: "supplier-risk-change",
      eventType: "supplierrisk.score.changed",
      message: "Supplier risk increased.",
      payload: {
        supplier: "Supplier ABC",
        new_tier: "high",
        explanation: "Repeated delivery delays increased supplier risk.",
      },
    };

    render(<AlertsPanel {...defaultProps} alerts={[supplierAlert]} />);

    expect(
      screen.getByText(
        /Repeated delivery delays increased supplier risk/,
      ),
    ).toBeInTheDocument();
  });

  it("does not duplicate alert messages and replaces payload IDs with display names", () => {
    const producerDetail =
      "Stock update for SKU-000123 at WH-BLR-01.";

    const stockAlert: AlertMessage = {
      ...getMockAlert(),
      id: "stock-fix-1",
      message: producerDetail,
      payload: {
        sku_id: "SKU-000123",
        warehouse_id: "WH-BLR-01",
        quantity_on_hand: 35,
        reorder_point: 15,
        message: producerDetail,
        explanation: producerDetail,
      },
    };

    render(
      <AlertsPanel
        {...defaultProps}
        alerts={[stockAlert]}
        productNames={{ "SKU-000123": "Product ABC" }}
        warehouseNames={{ "WH-BLR-01": "Bengaluru Warehouse" }}
      />,
    );

    const alertButton = screen.getByRole("button", {
      name: /press enter to view details/i,
    });

    expect(alertButton).toHaveTextContent(
      "Stock update for Product ABC (SKU-000123) at Bengaluru Warehouse.",
    );

    expect(alertButton).not.toHaveTextContent("WH-BLR-01");

    expect(
      alertButton.textContent?.match(/Stock update for Product ABC/g),
    ).toHaveLength(1);
  });

  it("displays numeric run IDs in pipeline alerts", () => {
    const pipelineAlert: AlertMessage = {
      ...getMockAlert(),
      id: "pipeline-1",
      type: "system",
      eventType: "data.pipeline.completed",
      message: "Pipeline completed.",
      payload: {
        run_id: 1042,
        status: "completed",
      },
    };

    render(<AlertsPanel {...defaultProps} alerts={[pipelineAlert]} />);

    expect(screen.getByText(/1042/)).toBeInTheDocument();
    expect(screen.queryByText(/Unknown/)).not.toBeInTheDocument();
  });

  it("shows forecast change alert", () => {
    const forecastAlert: AlertMessage = {
      ...alert,
      id: "alert-2",
      type: "forecast-change",
      severity: "info",
      message: "Forecast changed for Product XYZ.",
    };

    render(<AlertsPanel {...defaultProps} alerts={[forecastAlert]} />);

    expect(screen.getByText("Forecast Change")).toBeInTheDocument();

    expect(
      screen.getByText("Forecast changed for Product XYZ."),
    ).toBeInTheDocument();
  });

  it("shows system status alert", () => {
    const systemAlert: AlertMessage = {
      ...alert,
      id: "alert-3",
      type: "system",
      severity: "critical",
      message: "System service is unavailable.",
    };

    render(<AlertsPanel {...defaultProps} alerts={[systemAlert]} />);

    expect(screen.getByText("System Status")).toBeInTheDocument();

    expect(
      screen.getByText("System service is unavailable."),
    ).toBeInTheDocument();
  });

  it("displays the Critical severity badge", () => {
    const testAlert: AlertMessage = {
      ...alert,
      severity: "critical",
    };

    render(<AlertsPanel {...defaultProps} alerts={[testAlert]} />);

    expect(screen.getByText("Critical", { selector: '[data-slot="badge"]' })).toBeInTheDocument();
  });

  it("displays the Warning severity badge", () => {
    const testAlert: AlertMessage = {
      ...alert,
      severity: "warning",
    };

    render(<AlertsPanel {...defaultProps} alerts={[testAlert]} />);

    expect(screen.getByText("Warning", { selector: '[data-slot="badge"]' })).toBeInTheDocument();
  });

  it("displays the Info severity badge", () => {
    const testAlert: AlertMessage = {
      ...alert,
      severity: "info",
    };

    render(<AlertsPanel {...defaultProps} alerts={[testAlert]} />);

    expect(
      screen.getByText("Info", { selector: '[data-slot="badge"]' }),
    ).toBeInTheDocument();
  });

  it("defaults missing severity to Info", () => {
    const testAlert = {
      ...alert,
      severity: undefined,
    } as unknown as AlertMessage;

    render(<AlertsPanel {...defaultProps} alerts={[testAlert]} />);

    expect(
      screen.getByText("Info", { selector: '[data-slot="badge"]' }),
    ).toBeInTheDocument();
  });

  it("sorts Critical alerts before Warning and Info", () => {
    const alerts: AlertMessage[] = [
      { ...alert, id: "info", severity: "info" },
      { ...alert, id: "warning", severity: "warning" },
      { ...alert, id: "critical", severity: "critical" },
    ];

    render(<AlertsPanel {...defaultProps} alerts={alerts} />);

    const articles = screen.getAllByRole("button", {
      name: /Low Stock Item Alert/,
    });

    expect(articles[0]).toHaveTextContent("Critical");
    expect(articles[1]).toHaveTextContent("Warning");
  });

  it("filters alerts by selected severity", () => {
    const alerts: AlertMessage[] = [
      { ...alert, id: "critical", severity: "critical" },
      { ...alert, id: "warning", severity: "warning" },
      { ...alert, id: "info", severity: "info" },
    ];

    render(<AlertsPanel {...defaultProps} alerts={alerts} />);

    fireEvent.click(
      screen.getByRole("button", { name: "Warning", pressed: false }),
    );

    const alertItems = screen.getAllByRole("button", {
      name: /press enter to view details/i,
    });

    expect(alertItems).toHaveLength(1);
    expect(alertItems[0]).toHaveTextContent("Warning");
  });

  it("renders only a small window of alerts when 10,000 alerts are provided", () => {
    const virtualAlerts: AlertMessage[] = Array.from(
      { length: 10_000 },
      (_, index) => ({
        ...alert,
        id: `virtual-alert-${index}`,
        title: `Virtual Alert ${index}`,
        message: `Synthetic alert ${index}`,
        timestamp: new Date(
          Date.UTC(2026, 9, 15, 0, 0, index),
        ).toISOString(),
      }),
    );

    render(<AlertsPanel {...defaultProps} alerts={virtualAlerts} />);

    const renderedAlerts = screen.getAllByRole("button", {
      name: /press enter to view details/i,
    });

    expect(renderedAlerts.length).toBeGreaterThan(0);
    expect(renderedAlerts.length).toBeLessThan(10);

    expect(
      screen.getByRole("button", {
        name: /Synthetic alert 0.*press enter to view details/i,
      }),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("button", {
        name: /Synthetic alert 9999.*press enter to view details/i,
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.getByText("Showing 10,000 of 10,000 alerts"),
    ).toBeInTheDocument();
  });

  it("removes an alert after 5.5 seconds", () => {
    const onRemove = vi.fn();

    vi.useFakeTimers();

    try {
      render(<AlertsPanel {...defaultProps} onRemove={onRemove} />);

      expect(
        screen.getByText("Product ABC is running low."),
      ).toBeInTheDocument();

      act(() => {
        vi.advanceTimersByTime(5500);
      });

      expect(onRemove).toHaveBeenCalledWith("alert-1");
    } finally {
      vi.useRealTimers();
    }
  });

  it("has an accessible loading state", () => {
    render(<AlertsPanel {...defaultProps} isConnecting={true} alerts={[]} />);

    const loadingState = screen.getByRole("status");

    expect(loadingState).toBeInTheDocument();
    expect(loadingState).toHaveAttribute("aria-busy", "true");
    expect(loadingState).toHaveAttribute("aria-label", "Loading live alerts");
  });

  it("has an accessible error state", () => {
    render(<AlertsPanel {...defaultProps} failed={true} alerts={[]} />);

    const errorState = screen.getByRole("alert");

    expect(errorState).toBeInTheDocument();
    expect(errorState).toHaveTextContent(
      "Unable to connect to the alerts service.",
    );
  });

  it("has accessible individual alert", () => {
    render(<AlertsPanel {...defaultProps} />);

    const alertItem = screen.getByRole("button", {
      name: /Low Stock Item Alert: Product ABC is running low/,
    });

    expect(alertItem).toBeInTheDocument();
  });

  it("only auto-dismisses alerts that are visible", () => {
    vi.useFakeTimers();

    try {
      const onRemove = vi.fn();

      const alerts = ["a", "b", "c"].map((id) => ({
        ...alert,
        id,
      }));

      render(
        <AlertsPanel {...defaultProps} alerts={alerts} onRemove={onRemove} />,
      );

      act(() => {
        vi.advanceTimersByTime(5600);
      });

      expect(onRemove).toHaveBeenCalledWith("a");
      expect(onRemove).toHaveBeenCalledWith("b");
      expect(onRemove).not.toHaveBeenCalledWith("c");
    } finally {
      vi.useRealTimers();
    }
  });

  it("has accessible individual alert", () => {
    render(<AlertsPanel {...defaultProps} />);

    const alertItem = screen.getByRole("button", {
      name: /Low Stock Item Alert: Product ABC is running low/,
    });

    expect(alertItem).toBeInTheDocument();
  });

  it("auto-dismisses the alerts on screen, not hidden ones", () => {
    vi.useFakeTimers();
    try {
      const onRemove = vi.fn();
      // Newest first, the order App.tsx keeps alerts in.
      const alerts: AlertMessage[] = [
        { ...alert, id: "info-new", severity: "info" },
        { ...alert, id: "info-old", severity: "info" },
        { ...alert, id: "critical-old", severity: "critical" },
      ];

      render(
        <AlertsPanel {...defaultProps} alerts={alerts} onRemove={onRemove} />,
      );

      // Sorted: critical-old and info-new are on screen, info-old is hidden.
      act(() => {
        vi.advanceTimersByTime(5600);
      });

      expect(onRemove).toHaveBeenCalledWith("critical-old");
      expect(onRemove).toHaveBeenCalledWith("info-new");
      expect(onRemove).not.toHaveBeenCalledWith("info-old");
    } finally {
      vi.useRealTimers();
    }
  });

  it("displays product and warehouse names in the alert and drawer", () => {
    const alert = getMockAlert();

    render(
      <AlertsPanel
        {...defaultProps}
        alerts={[alert]}
        onRemove={vi.fn()}
        productNames={{
          "SKU-000123": "Steel Fastener Set 50pc",
        }}
        warehouseNames={{
          "WH-BLR-01": "Bangalore Central DC",
        }}
      />,
    );

    expect(
      screen.getByText(/Steel Fastener Set 50pc/),
    ).toBeInTheDocument();

    expect(
      screen.getByText(/Steel Fastener Set 50pc \(SKU-000123\)/),
    ).toBeInTheDocument();

    expect(
      screen.getByText(/Bangalore Central DC/),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", {
        name: /press enter to view details/i,
      }),
    );

    const dialog = screen.getByRole("dialog");

    expect(dialog).toHaveTextContent("Steel Fastener Set 50pc (SKU-000123)");
    expect(dialog).toHaveTextContent("Bangalore Central DC (WH-BLR-01)");
  });

  it("falls back to IDs when product and warehouse names are missing", () => {
    const alert = getMockAlert();

    render(
      <AlertsPanel
        {...defaultProps}
        alerts={[alert]}
        onRemove={vi.fn()}
        productNames={{}}
        warehouseNames={{}}
      />,
    );

    expect(screen.getByText(/SKU-000123/)).toBeInTheDocument();
    expect(screen.getByText(/WH-BLR-01/)).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", {
        name: /press enter to view details/i,
      }),
    );

    const dialog = screen.getByRole("dialog");

    expect(dialog).toHaveTextContent("SKU-000123");
    expect(dialog).toHaveTextContent("WH-BLR-01");
    expect(dialog).not.toHaveTextContent("undefined");
  });

  describe("live announcements", () => {
    beforeEach(() => {
      vi.useFakeTimers();
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    function liveAlert(
      i: number,
      severity: AlertMessage["severity"] = "warning",
      message = `${severity} message ${i}.`,
    ): AlertMessage {
      return { ...alert, id: `live-${severity}-${i}`, severity, message };
    }

    function liveRegion(level: "polite" | "assertive"): HTMLElement {
      const region = document.querySelector<HTMLElement>(
        `[aria-live="${level}"][aria-atomic="true"]`,
      );

      if (!region) {
        throw new Error(`No ${level} live region`);
      }

      return region;
    }

    function waitForAnnouncement(ms = ALERT_ANNOUNCE_CLEAR_MS) {
      act(() => {
        vi.advanceTimersByTime(ms);
      });
    }

    it("keeps the live regions mounted with no alerts and announces the first critical alert", () => {
      const { rerender } = render(
        <AlertsPanel {...defaultProps} isConnecting={true} alerts={[]} />,
      );

      const region = liveRegion("assertive");

      rerender(<AlertsPanel {...defaultProps} alerts={[]} />);
      rerender(
        <AlertsPanel {...defaultProps} alerts={[liveAlert(1, "critical")]} />,
      );
      waitForAnnouncement();

      expect(liveRegion("assertive")).toBe(region);
      expect(region).toHaveTextContent(/critical alert/i);
      expect(region).toHaveTextContent("critical message 1.");
    });

    it("announces warning alerts politely", () => {
      const { rerender } = render(<AlertsPanel {...defaultProps} alerts={[]} />);

      rerender(<AlertsPanel {...defaultProps} alerts={[liveAlert(1)]} />);
      waitForAnnouncement();

      expect(liveRegion("polite")).toHaveTextContent(/warning alert/i);
      expect(liveRegion("polite")).toHaveTextContent("warning message 1.");
    });

    it("sums up a burst of warnings in one announcement", () => {
      const { rerender } = render(<AlertsPanel {...defaultProps} alerts={[]} />);

      let list: AlertMessage[] = [];

      for (let i = 1; i <= 31; i += 1) {
        list = [liveAlert(i), ...list];
        rerender(<AlertsPanel {...defaultProps} alerts={list} />);
        waitForAnnouncement(50);
      }

      waitForAnnouncement(ALERT_ANNOUNCE_THROTTLE_MS);

      const text = liveRegion("polite").textContent ?? "";

      expect(text).toMatch(/^30 new alerts\. Latest: Warning alert: .*warning message 31\.$/);
      expect(text.match(/alert:/g)).toHaveLength(1);
    });

    it("announces a throttled warning later without waiting for another alert", () => {
      const { rerender } = render(<AlertsPanel {...defaultProps} alerts={[]} />);

      rerender(<AlertsPanel {...defaultProps} alerts={[liveAlert(1)]} />);
      waitForAnnouncement(1000);
      rerender(
        <AlertsPanel {...defaultProps} alerts={[liveAlert(2), liveAlert(1)]} />,
      );
      waitForAnnouncement();

      expect(liveRegion("polite")).toHaveTextContent("warning message 1.");

      waitForAnnouncement(ALERT_ANNOUNCE_THROTTLE_MS);

      expect(liveRegion("polite")).toHaveTextContent("warning message 2.");
    });

    it("reads a second alert with the same text again", () => {
      const first = liveAlert(1, "critical", "Cold chain breach.");
      const second = liveAlert(2, "critical", "Cold chain breach.");
      const { rerender } = render(<AlertsPanel {...defaultProps} alerts={[]} />);

      rerender(<AlertsPanel {...defaultProps} alerts={[first]} />);
      waitForAnnouncement();
      rerender(<AlertsPanel {...defaultProps} alerts={[second, first]} />);
      waitForAnnouncement(0);

      expect(liveRegion("assertive")).toBeEmptyDOMElement();

      waitForAnnouncement();

      expect(liveRegion("assertive")).toHaveTextContent("Cold chain breach.");
    });
  });

  it("closes the alert drawer with Escape and restores focus", () => {
    render(<AlertsPanel {...defaultProps} />);

    const alertButton = screen.getByRole("button", {
        name: /press enter to view details/i,
    });

    alertButton.focus();
    fireEvent.click(alertButton);

    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeInTheDocument();

    fireEvent.keyDown(dialog, { key: "Escape"});

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(alertButton).toHaveFocus();
  });

  it("has no accessibility violations in English", async () => {
    await act(async () => {
      await i18n.changeLanguage("en");
    });

    const { container } = render(<AlertsPanel {...defaultProps} />);

    const results = await axe(container);

    expect(results.violations).toEqual([]);
    expect(document.documentElement).toHaveAttribute("lang", "en");
  });

  it("has no accessibility violations in Hindi", async () => {
    try {
      await act(async () => {
        await i18n.changeLanguage("hi");
      });

      expect(document.documentElement).toHaveAttribute("lang", "hi");

      const { container } = render(<AlertsPanel {...defaultProps} />);

      const results = await axe(container);

      expect(results.violations).toEqual([]);
    } finally {
      await act(async () => {
        await i18n.changeLanguage("en");
      });
    }
  });

  it("has no accessibility violations in the Hindi alert drawer", async () => {
    try {
      await act(async () => {
        await i18n.changeLanguage("hi");
      });

      const liveAlert = getMockAlert();

      render(
        <AlertsPanel
          {...defaultProps}
          alerts={[liveAlert]}
          productNames={{ "SKU-000123": "Product ABC" }}
          warehouseNames={{ "WH-BLR-01": "Bengaluru Warehouse" }}
        />,
      );
      act(() => {
        fireEvent.click(
          screen.getByRole("button", {
            name: new RegExp(i18n.t("alerts.titles.lowStock")),
          }),
        );
      });

      expect(screen.getByRole("dialog")).toBeInTheDocument();
      expect(
        screen.getByText(i18n.t("alerts.detailsTitle")),
      ).toBeInTheDocument();

      const results = await axe(screen.getByRole("dialog"));

      expect(results.violations).toEqual([]);
      expect(document.documentElement).toHaveAttribute("lang", "hi");
    } finally {
      await act(async () => {
        await i18n.changeLanguage("en");
      });
    }
  });

  it("announces a critical alert that arrives when an ETA update replaces the top card", () => {
    const etaFirst: AlertMessage = {
      id: "eta-1",
      type: "shipment-eta-update",
      severity: "info",
      message: "ETA moved.",
      timestamp: "2026-09-10T10:30:00.000Z",
      shipmentId: "SHP-2026-000077",
      predictedAt: "2026-09-10T10:00:00.000Z",
    };
    const etaSecond: AlertMessage = {
      ...etaFirst,
      id: "eta-2",
      predictedAt: "2026-09-10T11:00:00.000Z",
    };
    const critical: AlertMessage = {
      ...alert,
      id: "critical-1",
      severity: "critical",
      message: "Cold chain breach.",
    };

    vi.useFakeTimers();

    try {
      const { container, rerender } = render(
        <AlertsPanel {...defaultProps} alerts={[etaFirst, alert]} />,
      );

      rerender(
        <AlertsPanel {...defaultProps} alerts={[etaSecond, critical, alert]} />,
      );

      act(() => {
        vi.advanceTimersByTime(ALERT_ANNOUNCE_CLEAR_MS);
      });

      expect(
        container.querySelector('[aria-live="assertive"]'),
      ).toHaveTextContent("Cold chain breach.");
    } finally {
      vi.useRealTimers();
    }
  });

  it("opens the alert drawer from the URL", () => {
    window.history.replaceState({}, "", "/?alert=alert-1");

    render(<AlertsPanel {...defaultProps} />);

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "Product ABC is running low.",
    );
  });

  it("removes the alert parameter when the drawer closes", () => {
    window.history.replaceState({}, "", "/?alert=alert-1");

    render(<AlertsPanel {...defaultProps} />);

    fireEvent.click(
      screen.getByRole("button", { name: /close alert details/i }),
    );

    expect(new URLSearchParams(window.location.search).has("alert")).toBe(
      false,
    );
  });

  it("restores the alert drawer when navigating Back and Forward", async () => {
    render(<AlertsPanel {...defaultProps} />);

    fireEvent.click(
      screen.getByRole("button", {
        name: /press enter to view details/i,
      }),
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(window.location.search).toContain("alert=alert-1");

    act(() => {
      window.history.replaceState({}, "", "/");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    act(() => {
      window.history.replaceState({}, "", "/?alert=alert-1");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });

    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("shows Alert not found for an unknown alert URL", () => {
    window.history.replaceState({}, "", "/?alert=missing-alert");

    render(<AlertsPanel {...defaultProps} />);

    expect(screen.getByRole("alert")).toHaveTextContent("Alert not found.");
  });
});
