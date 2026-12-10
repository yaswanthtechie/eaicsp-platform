
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { mockNeedRefresh, mockUpdateServiceWorker } = vi.hoisted(() => ({
  mockNeedRefresh: { value: false },
  mockUpdateServiceWorker: vi.fn(),
}));

vi.mock("virtual:pwa-register/react", () => ({
  useRegisterSW: () => ({
    needRefresh: [mockNeedRefresh.value],
    updateServiceWorker: mockUpdateServiceWorker,
  }),
}));

import PWAUpdatePrompt from "../components/PWAUpdatePrompt";

describe("PWAUpdatePrompt", () => {
  beforeEach(() => {
    mockNeedRefresh.value = false;
    mockUpdateServiceWorker.mockClear();
  });

  afterEach(() => {
    cleanup();
  });

  it("does not render when no update is available", () => {
    render(<PWAUpdatePrompt />);

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reload" })).not.toBeInTheDocument();
  });

  it("renders the update prompt and reloads when clicked", () => {
    mockNeedRefresh.value = true;

    render(<PWAUpdatePrompt />);

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Update available, reload",
    );

    fireEvent.click(screen.getByRole("button", { name: "Reload" }));

    expect(mockUpdateServiceWorker).toHaveBeenCalledTimes(1);
    expect(mockUpdateServiceWorker).toHaveBeenCalledWith(true);
  });
});
