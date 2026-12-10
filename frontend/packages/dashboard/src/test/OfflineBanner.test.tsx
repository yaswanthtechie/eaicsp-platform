import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import OfflineBanner from "../components/OfflineBanner";

describe("OfflineBanner", () => {
  it("shows the offline message with the saved timestamp", () => {
    vi.setSystemTime(new Date("2026-12-01T16:30:00"));

    render(
      <OfflineBanner
        savedAt="2026-12-01T16:30:00"
        isOnline={false}
      />,
    );

    expect(
      screen.getByRole("status"),
    ).toHaveTextContent("Offline, data from");

    expect(screen.getByRole("status")).toHaveTextContent(
      new Date("2026-12-01T16:30:00").toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      }),
    );

    vi.useRealTimers();
  });

  it("shows a Retry button when online but the server is unavailable", () => {
    const onRetry = vi.fn();

    render(
      <OfflineBanner
        savedAt="2026-12-01T16:30:00"
        isOnline
        hasServerError
        onRetry={onRetry}
      />,
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "Couldn't reach the server",
    );

    expect(
      screen.getByRole("button", { name: "Retry" }),
    ).toBeInTheDocument();
  });

  it("does not render when online without a server error", () => {
    const { container } = render(
      <OfflineBanner
        savedAt="2026-12-01T16:30:00"
        isOnline
      />,
    );

    expect(container).toBeEmptyDOMElement();
  });
});
