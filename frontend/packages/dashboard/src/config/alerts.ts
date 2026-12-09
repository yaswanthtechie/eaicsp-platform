// Screen reader settings for the live alerts panel. Override in .env (see .env.example).

function readMs(value: string | undefined, fallback: number): number {
  if (value === undefined || value.trim() === "") {
    return fallback;
  }

  const parsed = Number(value);

  return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback;
}

/** Minimum gap between two polite (warning and info) announcements. */
export const ALERT_ANNOUNCE_THROTTLE_MS = readMs(
  import.meta.env.VITE_ALERT_ANNOUNCE_THROTTLE_MS,
  3000,
);
/** Gap between clearing a live region and writing new text, so identical text is read again. */
export const ALERT_ANNOUNCE_CLEAR_MS = 100;

/** Maximum number of alerts retained in dashboard memory. */
function readAlertLimit(value: string | undefined): number {
  if (!value || value.trim() === "") {
    return 10_000;
  }

  const parsed = Number(value);

  return Number.isSafeInteger(parsed) && parsed > 0
    ? parsed
    : 10_000;
}

export const MAX_ALERTS = readAlertLimit(
  import.meta.env.VITE_MAX_ALERTS,
);
