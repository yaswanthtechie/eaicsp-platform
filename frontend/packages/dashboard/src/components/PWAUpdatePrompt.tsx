import { useRegisterSW } from "virtual:pwa-register/react";
import { colors, space, radius } from "../tokens";

export default function PWAUpdatePrompt() {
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
        gap: space.md,
      }}
    >
      <span>Update available, reload</span>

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
        Reload
      </button>
    </div>
  );
}
