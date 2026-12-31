import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import {
  MemoryRouter,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import SavedViews from "../components/SavedViews";
import { saveView } from "../utils/savedViews";
import { parseIncidentUrlState } from "../utils/dashboardUrlState";

function LocationDisplay() {
  const location = useLocation();

  return (
    <div data-testid="current-location">
      {location.pathname}
      {location.search}
    </div>
  );
}

function renderSavedViews(initialPath = "/") {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <SavedViews />
      <LocationDisplay />
      <Routes>
        <Route path="/" element={<div>Dashboard page</div>} />
        <Route path="/incidents" element={<div>Incidents page</div>} />
        <Route path="/suppliers" element={<div>Suppliers page</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("SavedViews component", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("saves the current URL as a named view", () => {
    renderSavedViews("/incidents?severity=high");

    fireEvent.click(
      screen.getByRole("button", { name: /saved views/i }),
    );

    fireEvent.change(screen.getByLabelText("Saved view name"), {
      target: { value: "High severity incidents" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      screen.getByText("High severity incidents"),
    ).toBeTruthy();
  });

  it("opens a saved view on another route", () => {
    saveView("Supplier view", "/suppliers", "?sort=score");

    renderSavedViews("/");

    fireEvent.click(
      screen.getByRole("button", { name: /saved views/i }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Open" }));

    expect(screen.getByText("Suppliers page")).toBeTruthy();

    expect(screen.getByTestId("current-location").textContent).toBe(
      "/suppliers?sort=score",
    );
  });

  it("sanitizes tampered query parameters when opening a saved view", () => {
    saveView(
      "Tampered incident view",
      "/incidents",
      "?severity=invalid&sort=invalid&search=incident",
    );

    renderSavedViews("/");

    fireEvent.click(
      screen.getByRole("button", { name: /saved views/i }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Open" }));

    const currentLocation =
      screen.getByTestId("current-location").textContent ?? "";

    expect(currentLocation).toContain("/incidents?");

    const search = currentLocation.slice(
      currentLocation.indexOf("?"),
    );

    const state = parseIncidentUrlState(search);

    expect(state.severity).toBe("all");
    expect(state.sort).toBe("lastSeen-desc");
    expect(state.search).toBe("incident");
  });

  it("renames a saved view", () => {
    saveView("Old name", "/", "");

    renderSavedViews();

    fireEvent.click(
      screen.getByRole("button", { name: /saved views/i }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Rename" }));

    fireEvent.change(screen.getByLabelText("Rename saved view: Old name"), {
      target: { value: "New name" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Save Name" }));

    expect(screen.getByText("New name")).toBeTruthy();
  });

  it("deletes a saved view", () => {
    saveView("View to delete", "/", "");

    renderSavedViews();

    fireEvent.click(
      screen.getByRole("button", { name: /saved views/i }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(
      screen.queryByText("View to delete"),
    ).toBeNull();
  });
});
