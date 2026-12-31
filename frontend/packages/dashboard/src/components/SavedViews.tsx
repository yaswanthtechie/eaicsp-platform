import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { colors, radius, space } from "../tokens";
import {
  getSavedViews,
  saveView,
  renameSavedView,
  deleteSavedView,
  type SavedView,
} from "../utils/savedViews";

export default function SavedViews() {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();

  const [open, setOpen] = useState(false);
  const [views, setViews] = useState<SavedView[]>(getSavedViews);
  const [newName, setNewName] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingName, setEditingName] = useState("");
  const [error, setError] = useState("");

  const handleSave = () => {
    try {
      const updated = saveView(
        newName,
        location.pathname,
        location.search,
      );
      setViews(updated);
      setNewName("");
      setError("");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : t("savedViews.saveError"),
      );
    }
  };

  const handleOpen = (view: SavedView) => {
    navigate({
      pathname: view.pathname,
      search: view.search,
    });
    window.dispatchEvent(new PopStateEvent("popstate"));
    setOpen(false);
    setError("");
  };

  const handleRename = (id: string) => {
    try {
      setViews(renameSavedView(id, editingName));
      setEditingId(null);
      setEditingName("");
      setError("");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : t("savedViews.renameError"),
      );
    }
  };

  const handleDelete = (id: string) => {
    setViews(deleteSavedView(id));
    if (editingId === id) {
      setEditingId(null);
      setEditingName("");
    }
    setError("");
  };

  return (
    <div
      style={{
        position: "fixed",
        right: space.lg,
        bottom: space.lg,
        zIndex: 1000,
        color: colors.text,
      }}
    >
      {open && (
        <div
          style={{
            width: 320,
            maxWidth: "calc(100vw - 32px)",
            maxHeight: "65vh",
            overflowY: "auto",
            background: colors.surface,
            border: `1px solid ${colors.border}`,
            borderRadius: radius.md,
            padding: space.md,
            marginBottom: space.sm,
            boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
            boxSizing: "border-box",
          }}
        >
          <h2 style={{ marginTop: 0, fontSize: 18 }}>{t("savedViews.title")}</h2>

          <form
            onSubmit={(event) => {
              event.preventDefault();
              handleSave();
            }}
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: space.sm,
            }}
          >
            <input
              aria-label={t("savedViews.nameLabel")}
              value={newName}
              onChange={(event) => setNewName(event.target.value)}
              placeholder={t("savedViews.namePlaceholder")}
              maxLength={80}
              style={{
                minWidth: 0,
                flex: 1,
                padding: space.sm,
                borderRadius: radius.sm,
                border: `1px solid ${colors.border}`,
                background: colors.bg,
                color: colors.text,
              }}
            />
            <Button type="submit">{t("savedViews.save")}</Button>
          </form>

          {error && (
            <p role="alert" style={{ color: colors.warning }}>
              {error}
            </p>
          )}

          {views.length === 0 ? (
            <p style={{ color: colors.textMuted }}>{t("savedViews.empty")}</p>
          ) : (
            <ul
              style={{
                listStyle: "none",
                padding: 0,
                marginBottom: 0,
              }}
            >
              {views.map((view) => (
                <li
                  key={view.id}
                  style={{
                    borderTop: `1px solid ${colors.border}`,
                    paddingTop: space.sm,
                    marginTop: space.sm,
                  }}
                >
                  {editingId === view.id ? (
                    <form
                      onSubmit={(event) => {
                        event.preventDefault();
                        handleRename(view.id);
                      }}
                    >
                      <input
                        aria-label={t("savedViews.renameLabel", {
                          name: view.name,
                        })}
                        value={editingName}
                        onChange={(event) =>
                          setEditingName(event.target.value)
                        }
                        maxLength={80}
                        autoFocus
                        style={{
                          boxSizing: "border-box",
                          width: "100%",
                          padding: space.sm,
                          background: colors.bg,
                          color: colors.text,
                          border: `1px solid ${colors.border}`,
                          borderRadius: radius.sm,
                        }}
                      />
                      <div style={{ display: "flex", flexWrap: "wrap", gap: space.sm, marginTop: space.sm }}>
                        <Button type="submit">{t("savedViews.saveName")}</Button>
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() => {
                            setEditingId(null);
                             setEditingName("");
                          }}
                        >
                          {t("savedViews.cancel")}
                        </Button>
                      </div>
                    </form>
                  ) : (
                    <>
                      <strong>{view.name}</strong>
                      <p
                        style={{
                          color: colors.textMuted,
                          fontSize: 12,
                          margin: `${space.xs}px 0`,
                          overflowWrap: "anywhere",
                        }}
                      >
                        {view.pathname}
                      </p>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: space.sm }}>
                        <Button type="button" size="sm" onClick={() => handleOpen(view)}>
                          {t("savedViews.open")}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setEditingId(view.id);
                            setEditingName(view.name);
                            setError("");
                          }}
                        >
                          {t("savedViews.rename")}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => handleDelete(view.id)}
                        >
                          {t("savedViews.delete")}
                        </Button>
                      </div>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div style={{ display: "flex", justifyContent: "flex-end" }}>
        <Button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          aria-label={
            open
              ? t("savedViews.closeButton")
              : t("savedViews.openButton", { count: views.length })
          }
        >
          {open ? t("savedViews.closeButton") : t("savedViews.button", { count: views.length })}
        </Button>
      </div>
    </div>
  );
}
