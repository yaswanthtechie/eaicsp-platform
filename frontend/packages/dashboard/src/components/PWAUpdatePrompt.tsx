import { useRegisterSW } from "virtual:pwa-register/react";
import { useTranslation } from "react-i18next";
import { colors, space, radius } from "../tokens";

export default function PWAUpdatePrompt() {
  const { t } = useTranslation();

  const {
    needRefresh: [needRefresh],
    updateServiceWorker,
  } = useRegisterSW();

  if (!needRefresh) return null;

  return (
    <div
      role="alert"
      style={{
        position: "fixed",
        bottom: space.lg,
        right: space.lg,
        zIndex: 9999,
        background: colors.surface,
        color: colors.text,
        border: `1px solid ${colors.primary}`,
        borderRadius: radius.md,
        padding: space.md,
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: space.md,
        maxWidth: "calc(100vw - 32px)",
        boxSizing: "border-box",
      }}
    >
      <span>{t("pwaUpdate.message")}</span>

      <button
        type="button"
        onClick={() => updateServiceWorker(true)}
        style={{
          background: colors.primary,
          color: colors.bg,
          border: "none",
          padding: `${space.sm}px ${space.md}px`,
          borderRadius: radius.sm,
          cursor: "pointer",
        }}
      >
        {t("pwaUpdate.reload")}
      </button>
    </div>
  );
}
