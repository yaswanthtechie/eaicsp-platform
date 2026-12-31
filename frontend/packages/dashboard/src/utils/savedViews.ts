import { getAuthSession } from "../api/auth";
import { MAX_SAVED_VIEWS } from "../config/savedViews";
import i18n from "../i18n";

export const SAVED_VIEWS_KEY = "dashboard_saved_views";
export interface SavedView {
  id: string;
  name: string;
  pathname: string;
  search: string;
  createdAt: string;
  updatedAt: string;
}

/**
 * Use the authenticated user's JWT subject as the storage key.
 * Fall back to the original key when no authenticated session exists.
 */
export function getSavedViewsStorageKey(): string {
  const userId = getAuthSession()?.userId;
  return userId
    ? `${SAVED_VIEWS_KEY}:${encodeURIComponent(userId)}`
    : SAVED_VIEWS_KEY;
}

function readSavedViews(): SavedView[] {
  try {
    const raw = localStorage.getItem(getSavedViewsStorageKey());
    if (!raw) return [];

    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];

    return parsed.filter(
      (item): item is SavedView =>
        typeof item === "object" &&
        item !== null &&
        typeof item.id === "string" &&
        typeof item.name === "string" &&
        typeof item.pathname === "string" &&
        typeof item.search === "string" &&
        typeof item.createdAt === "string" &&
        typeof item.updatedAt === "string",
    );
  } catch {
    return [];
  }
}

function writeSavedViews(views: SavedView[]): void {
  localStorage.setItem(
    getSavedViewsStorageKey(),
    JSON.stringify(views),
  );
}

export function getSavedViews(): SavedView[] {
  return readSavedViews();
}

export function saveView(
  name: string,
  pathname: string,
  search: string,
): SavedView[] {
  const trimmedName = name.trim();

  if (!trimmedName) {
    throw new Error(i18n.t("savedViews.errors.nameRequired"));
  }

  const views = readSavedViews();

  if (views.length >= MAX_SAVED_VIEWS) {
    throw new Error(
      i18n.t("savedViews.errors.limitReached", {
        count: MAX_SAVED_VIEWS,
      }),
    );
  }

  const now = new Date().toISOString();

  const newView: SavedView = {
    id: crypto.randomUUID(),
    name: trimmedName,
    pathname,
    search,
    createdAt: now,
    updatedAt: now,
  };

  const updated = [...views, newView];
  writeSavedViews(updated);
  return updated;
}

export function renameSavedView(id: string, name: string): SavedView[] {
  const trimmedName = name.trim();

  if (!trimmedName) {
    throw new Error(i18n.t("savedViews.errors.nameRequired"));
  }

  const now = new Date().toISOString();

  const updated = readSavedViews().map((view) =>
    view.id === id
      ? { ...view, name: trimmedName, updatedAt: now }
      : view,
  );

  writeSavedViews(updated);
  return updated;
}

export function deleteSavedView(id: string): SavedView[] {
  const updated = readSavedViews().filter((view) => view.id !== id);
  writeSavedViews(updated);
  return updated;
}
