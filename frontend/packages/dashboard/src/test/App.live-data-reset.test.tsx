import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import type { WebSocketMessage } from "../types/forecast";
import type { IncidentEvent } from "../types/incident";

const mocks = vi.hoisted(() => ({
  onMessage: undefined as
    ((data: WebSocketMessage | IncidentEvent) => void) | undefined,
  login: vi.fn(),
  saveAuthSession: vi.fn(),
  getAuthSession: vi.fn(),
  clearAuthSession: vi.fn(),
  logout: vi.fn(),
  clearUserData: vi.fn(),
  refreshAuthSession: vi.fn(),
  getTokenExpiry: vi.fn(),
}));

vi.mock("../hooks/useWebSocket", () => ({
  useWebSocket: ({
    onMessage,
  }: {
    onMessage: (data: WebSocketMessage | IncidentEvent) => void;
  }) => {
    mocks.onMessage = onMessage;

    return {
      connected: true,
      isConnecting: false,
      failed: false,
      retryConnection: vi.fn(),
    };
  },
}));

vi.mock("../api/auth", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/auth")>();

  return {
    ...actual,
    login: mocks.login,
    saveAuthSession: mocks.saveAuthSession,
    getAuthSession: mocks.getAuthSession,
    clearAuthSession: mocks.clearAuthSession,
    logout: mocks.logout,
    refreshAuthSession: mocks.refreshAuthSession,
    getTokenExpiry: mocks.getTokenExpiry,
  };
});

vi.mock("../utils/clearUserData", () => ({
  clearUserData: mocks.clearUserData,
}));

vi.mock("../components/AlertsPanel", () => ({
  default: ({ alerts }: { alerts: { id: string }[] }) => (
    <div>
      Alerts Panel
      {alerts.map((alert) => (
        <div key={alert.id}>Alert: {alert.id}</div>
      ))}
    </div>
  ),
}));

vi.mock("../components/PWAUpdatePrompt", () => ({
  default: () => null,
}));

vi.mock("../components/Dashboard", () => ({
  default: () => <div>Dashboard</div>,
}));

vi.mock("../pages/Incidents", () => ({
  default: ({ incidents }: { incidents: { incident_id: string }[] }) => (
    <div>
      {incidents.length === 0 ? (
        <p>No incidents received yet.</p>
      ) : (
        incidents.map((incident) => (
          <div key={incident.incident_id}>{incident.incident_id}</div>
        ))
      )}
    </div>
  ),
}));

const firstSession = {
  access_token: "first-token",
  refresh_token: "first-refresh",
  token_type: "Bearer",
  role: "ceo" as const,
};

const secondSession = {
  access_token: "second-token",
  refresh_token: "second-refresh",
  token_type: "Bearer",
  role: "warehouse_manager" as const,
};

const testAlert: WebSocketMessage = {
  id: "alert-before-logout",
  type: "low-stock",
  severity: "warning",
  title: "Low stock detected",
  message: "SKU-000123 is below its reorder point",
  timestamp: "2026-12-10T08:00:00.000Z",
};

const testIncident: IncidentEvent = {
  event_id: "00000000-0000-4000-8000-000000000001",
  event_type: "anomaly.incident",
  event_version: 1,
  producer: "anomaly-detection-service",
  occurred_at: "2026-12-09T08:00:00.000Z",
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
  },
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("App live data reset on logout", () => {
  beforeEach(() => {
    vi.resetModules();
    vi.stubEnv("VITE_USE_MOCK_AUTH", "false");
    vi.stubEnv("VITE_USE_MOCK_WS", "false");

    vi.doMock("../api/dashboardGraphql", () => ({
      useDashboardData: vi.fn(() => ({
        data: undefined,
        loading: false,
        error: undefined,
        refetch: vi.fn(),
      })),
    }));

    mocks.onMessage = undefined;
    mocks.login.mockReset();
    mocks.saveAuthSession.mockReset();
    mocks.getAuthSession.mockReset();
    mocks.clearAuthSession.mockReset();
    mocks.logout.mockReset().mockResolvedValue(undefined);
    mocks.clearUserData.mockReset().mockResolvedValue(undefined);
    mocks.refreshAuthSession.mockReset().mockResolvedValue(firstSession);
    mocks.getTokenExpiry
      .mockReset()
      .mockReturnValue(Math.floor(Date.now() / 1000) + 3600);
  });

  it("clears alerts and incidents when one role logs out and another logs in", async () => {
    let currentSession: typeof firstSession | typeof secondSession | null =
      null;

    mocks.login.mockResolvedValue({
      access_token: "token",
      refresh_token: "refresh",
      token_type: "Bearer",
    });

    mocks.saveAuthSession.mockImplementation(() => {
      currentSession = currentSession === null ? firstSession : secondSession;

      return currentSession;
    });

    mocks.getAuthSession.mockImplementation(() => currentSession);

    const { default: App } = await import("../App");

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getAllByLabelText("Email")[0], {
      target: { value: "ceo@example.com" },
    });

    fireEvent.change(screen.getByPlaceholderText("Password"), {
      target: { value: "password123" },
    });

    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await screen.findByText("Alerts Panel");

    expect(mocks.onMessage).toBeDefined();

    let nextFrameId = 0;
    const frameCallbacks = new Map<number, FrameRequestCallback>();
    const cancelledFrameIds: number[] = [];

    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
      const id = ++nextFrameId;
      frameCallbacks.set(id, callback);
      return id;
    });

    vi.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => {
      cancelledFrameIds.push(id);
      console.trace("requestAnimationFrame cancelled:", id);
    });

    act(() => {
      mocks.onMessage?.(testAlert);
      mocks.onMessage?.(testIncident);
    });

    await act(async () => {
      const callbacks = [...frameCallbacks.values()];
      callbacks.forEach((callback) => callback(performance.now()));
      await Promise.resolve();
    });

    expect(
      await screen.findByText("Alert: alert-before-logout"),
    ).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /log out|logout/i }));
    });

    await screen.findByRole("button", { name: /sign in/i });

    expect(mocks.clearUserData).toHaveBeenCalled();
    expect(mocks.clearAuthSession).toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "warehouse@example.com" },
    });

    fireEvent.change(screen.getByPlaceholderText("Password"), {
      target: { value: "password123" },
    });

    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await screen.findByText("Alerts Panel");

    expect(screen.queryByText("Alert: alert-before-logout")).toBeNull();

    fireEvent.click(screen.getByRole("link", { name: /anomaly incidents/i }));

    expect(await screen.findByText("No incidents received yet.")).toBeTruthy();
  });

  it("keeps the WebSocket active when navigating from dashboard to incidents", async () => {
    let currentSession: typeof firstSession | null = null;

    mocks.login.mockResolvedValue({
      access_token: "token",
      refresh_token: "refresh",
      token_type: "Bearer",
    });

    mocks.saveAuthSession.mockImplementation(() => {
      currentSession = firstSession;
      return currentSession;
    });

    mocks.getAuthSession.mockImplementation(() => currentSession);

    const { default: App } = await import("../App");

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "ceo@example.com" },
    });

    fireEvent.change(screen.getByPlaceholderText("Password"), {
      target: { value: "password123" },
    });

    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    const incidentsLink = await screen.findByRole("link", {
      name: /anomaly incidents/i,
    });

    expect(mocks.onMessage).toBeDefined();

    fireEvent.click(incidentsLink);

    expect(await screen.findByText("No incidents received yet.")).toBeTruthy();

    await act(async () => {
      mocks.onMessage?.(testIncident);
    });

    expect(
      await screen.findByText(testIncident.payload.incident_id),
    ).toBeTruthy();
  });

  it("restores browser language after logout", async () => {
    let currentSession: typeof firstSession | null = null;

    mocks.login.mockResolvedValue({
      access_token: "token",
      refresh_token: "refresh",
      token_type: "Bearer",
    });

    mocks.saveAuthSession.mockImplementation(() => {
      currentSession = firstSession;
      return currentSession;
    });

    mocks.getAuthSession.mockImplementation(() => currentSession);

    const { default: i18n } = await import("../i18n");
    const { default: App } = await import("../App");

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>,
    );

    const emailInputs = screen.getAllByLabelText("Email");

    fireEvent.change(emailInputs[emailInputs.length - 1], {
      target: { value: "ceo@example.com" },
    });
    fireEvent.change(screen.getByPlaceholderText("Password"), {
      target: { value: "password123" },
    });

    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await screen.findByText("Alerts Panel");

    vi.spyOn(navigator, "language", "get").mockReturnValue("hi-IN");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /log out|logout/i }));
    });

    await waitFor(() => {
      expect(i18n.language).toBe("hi");
      expect(document.documentElement).toHaveAttribute("lang", "hi");
    });

    expect(mocks.clearAuthSession).toHaveBeenCalled();
  });
});
