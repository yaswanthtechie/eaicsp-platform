import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const authState = vi.hoisted(() => ({
  session: null as {
    access_token: string;
    refresh_token: string;
    token_type: string;
    expires_in: number;
    role: "ceo";
    userId: string;
  } | null,
}));

vi.mock("virtual:pwa-register/react", () => ({
  useRegisterSW: () => ({
    needRefresh: [false, vi.fn()],
    offlineReady: [false, vi.fn()],
    updateServiceWorker: vi.fn(),
  }),
}));

vi.mock("../api/auth", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/auth")>();

  return {
    ...actual,
    getAuthSession: vi.fn(() => authState.session),
    login: vi.fn(async () => ({
      access_token: "test-access-token",
      refresh_token: "test-refresh-token",
      token_type: "bearer",
    })),
    saveAuthSession: vi.fn(() => {
      authState.session = {
        access_token: "test-access-token",
        refresh_token: "test-refresh-token",
        token_type: "bearer",
        expires_in: 3600,
        role: "ceo",
        userId: "test-user",
      };
      return authState.session;
    }),
    getTokenExpiry: vi.fn(() => Date.now() + 3600000),
    refreshAuthSession: vi.fn(
      () => new Promise(() => {}),
    ),
    clearAuthSession: vi.fn(() => {
      authState.session = null;
    }),
  };
});

vi.mock("../pages/SupplierScorecard", () => ({
  default: () => (
    <div data-testid="supplier-scorecard">Supplier Scorecard</div>
  ),
}));

describe("App language restoration after authentication", () => {
  beforeEach(() => {
    authState.session = null;
    localStorage.clear();
    sessionStorage.clear();
    vi.stubEnv("VITE_USE_MOCK_AUTH", "false");
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
  });

  it("restores the saved Hindi language when signing in on /suppliers", async () => {
    localStorage.setItem("dashboard_language:test-user", "hi");

    const { default: App } = await import("../App");

    render(
      <MemoryRouter initialEntries={["/suppliers"]}>
        <App />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByRole("textbox", { name: /email/i }), {
      target: { value: "test@example.com" },
    });

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "test-password" },
    });

    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(
      await screen.findByTestId("supplier-scorecard"),
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(document.documentElement).toHaveAttribute("lang", "hi");
    });
  });
});
