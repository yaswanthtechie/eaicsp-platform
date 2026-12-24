import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import { getAuthSession } from "../api/auth";
import en from "./locales/en.json";
import hi from "./locales/hi.json";

export type AppLanguage = "en" | "hi";

const LANGUAGE_KEY_PREFIX = "dashboard_language";
const warnedMissingKeys = new Set<string>();

export function getLanguageStorageKey(
  userId?: string,
  isMockAuth = false,
): string {
  if (isMockAuth) {
    return `${LANGUAGE_KEY_PREFIX}:mock`;
  }

  return userId
    ? `${LANGUAGE_KEY_PREFIX}:${userId}`
    : `${LANGUAGE_KEY_PREFIX}:anonymous`;
}

export function getBrowserLanguage(): AppLanguage {
  if (
    typeof navigator !== "undefined" &&
    navigator.language.toLowerCase().startsWith("hi")
  ) {
    return "hi";
  }

  return "en";
}

export function getLanguagePreference(
  userId?: string,
  isMockAuth = false,
): AppLanguage {
  if (typeof localStorage === "undefined") {
    return getBrowserLanguage();
  }

  const stored = localStorage.getItem(
    getLanguageStorageKey(userId, isMockAuth),
  );

  return stored === "hi" || stored === "en"
    ? stored
    : getBrowserLanguage();
}

export async function setLanguagePreference(
  language: AppLanguage,
  userId?: string,
  isMockAuth = false,
): Promise<void> {
  if (typeof localStorage !== "undefined") {
    try {
      localStorage.setItem(
        getLanguageStorageKey(userId, isMockAuth),
        language,
      );
    } catch {
      // Language switching must still work if browser storage is unavailable.
    }
  }

  await i18n.changeLanguage(language);
}

export function clearLanguagePreference(
  userId?: string,
  isMockAuth = false,
): void {
  if (typeof localStorage !== "undefined") {
    localStorage.removeItem(
      getLanguageStorageKey(userId, isMockAuth),
    );
  }
}

// Keep the HTML language synchronized with the selected dashboard language.
function updateDocumentLanguage(language: string): void {
  if (typeof document === "undefined") {
    return;
  }

  document.documentElement.lang = language.startsWith("hi")
    ? "hi"
    : "en";
}

const initialSession = getAuthSession();
const initialLanguage = getLanguagePreference(
  initialSession?.userId,
  import.meta.env.VITE_USE_MOCK_AUTH === "true",
);

// Set the initial HTML language before React renders..
if (typeof document !== "undefined") {
  updateDocumentLanguage(initialLanguage);
}

// Update HTML language whenever i18next changes language.
i18n.on("languageChanged", updateDocumentLanguage);

void i18n
  .use(initReactI18next)
  .init({
    resources: {
      en: { translation: en },
      hi: { translation: hi },
    },
    lng: initialLanguage,
    fallbackLng: "en",
    supportedLngs: ["en", "hi"],
    interpolation: {
      escapeValue: false,
    },
    saveMissing: import.meta.env.DEV,
    missingKeyHandler: import.meta.env.DEV
      ? (_languages, namespace, key) => {
          const warningKey = `${namespace}:${key}`;

          if (!warnedMissingKeys.has(warningKey)) {
            warnedMissingKeys.add(warningKey);
            console.warn(
              `[i18n] Missing translation: ${warningKey}`,
            );
          }
        }
      : undefined,
  });

export default i18n;
