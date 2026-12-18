import { beforeEach, describe, expect, it } from "vitest";
import {
  deleteSavedView,
  getSavedViews,
  renameSavedView,
  saveView,
  SAVED_VIEWS_KEY,
} from "../utils/savedViews";
import { MAX_SAVED_VIEWS } from "../config/savedViews";

describe("saved views", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("saves and retrieves a view", () => {
    const views = saveView(
      "My Dashboard",
      "/",
      "?severity=high&warehouse=WH-BLR-01",
    );

    expect(views).toHaveLength(1);
    expect(views[0].name).toBe("My Dashboard");
    expect(views[0].pathname).toBe("/");
    expect(views[0].search).toBe("?severity=high&warehouse=WH-BLR-01");
    expect(getSavedViews()).toEqual(views);
  });

  it("persists saved views in localStorage", () => {
    const views = saveView("Persistent view", "/", "?severity=high");

    const stored = localStorage.getItem(SAVED_VIEWS_KEY);

    expect(stored).not.toBeNull();
    expect(JSON.parse(stored!)).toEqual(views);
    expect(getSavedViews()).toEqual(views);
  });

  it("renames an existing view", () => {
    const [view] = saveView("Old name", "/", "");

    const updated = renameSavedView(view.id, "New name");

    expect(updated[0].name).toBe("New name");
  });

  it("deletes a saved view", () => {
    const [view] = saveView("My Dashboard", "/", "");

    expect(deleteSavedView(view.id)).toEqual([]);
    expect(getSavedViews()).toEqual([]);
  });

  it("rejects an empty view name", () => {
    expect(() => saveView("   ", "/", "")).toThrow(
      "Enter a name for this saved view.",
    );
  });

  it("enforces the maximum saved-view count", () => {
    for (let index = 0; index < MAX_SAVED_VIEWS; index += 1) {
      saveView(`View ${index}`, "/", "");
    }

    expect(() => saveView("Extra view", "/", "")).toThrow(
      `You can save up to ${MAX_SAVED_VIEWS} views.`,
    );
  });

  it("returns an empty list when stored data is invalid", () => {
    localStorage.setItem(SAVED_VIEWS_KEY, "invalid-json");

    expect(getSavedViews()).toEqual([]);
  });
});
