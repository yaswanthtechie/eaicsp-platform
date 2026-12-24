import { useTranslation } from "react-i18next";
import { formatTime } from "../utils/formatting";
import { colors, radius, space } from "../tokens";

interface OfflineBannerProps {
  savedAt: string;
  isOnline: boolean;
  hasServerError?: boolean;
  onRetry?: () => void;
}

function OfflineBanner({ savedAt, isOnline, hasServerError = false, onRetry }: OfflineBannerProps) {
  const { t } = useTranslation();

  if (isOnline && !hasServerError) {
    return null;
  }

  const time = formatTime(savedAt);

  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        background: colors.surface,
        border: `1px solid ${colors.warning}`,
        borderRadius: radius.md,
        padding: space.sm,
        marginBottom: space.lg,
        color: colors.text,
        fontSize: 14,
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        flexWrap: "wrap",
        gap: space.sm,
      }}
    >
      <span>
        {isOnline
          ? t("offlineBanner.serverError", { time })
          : t("offlineBanner.offline", { time })}
      </span>

      {isOnline && hasServerError && onRetry && (
        <button
          type="button"
          onClick={onRetry}
          style={{
            background: colors.primary,
            color: colors.bg,
            border: "none",
            borderRadius: radius.sm,
            padding: `${space.xs}px ${space.sm}px`,
            cursor: "pointer",
          }}
        >
          {t("app.retry")}
        </button>
      )}
    </div>
  );
}

export default OfflineBanner;
