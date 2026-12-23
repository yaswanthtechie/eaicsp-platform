import i18n, { type AppLanguage } from "../i18n";

const TIME_ZONE = "Asia/Kolkata";

function getLocale(language?: AppLanguage): string {
  const currentLanguage = language ?? i18n.language;

  return currentLanguage === "hi" ? "hi-IN" : "en-IN";
}

export function formatNumber(
  value: number,
  language?: AppLanguage,
): string {
  return new Intl.NumberFormat(getLocale(language)).format(value);
}

export function formatCurrency(
  value: number,
  language?: AppLanguage,
): string {
  return new Intl.NumberFormat(getLocale(language), {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(value);
}

export function formatPercentage(
  value: number,
  language?: AppLanguage,
): string {
  return new Intl.NumberFormat(getLocale(language), {
    style: "percent",
    maximumFractionDigits: 2,
  }).format(value);
}

export function formatList(
  values: string[],
  language?: AppLanguage,
): string {
  return new Intl.ListFormat(getLocale(language), {
    style: "long",
    type: "conjunction",
  }).format(values);
}

export function formatMonth(value: Date): string {
  return new Intl.DateTimeFormat(getLocale(), {
    month: "short",
    timeZone: TIME_ZONE,
  }).format(value);
}

export function formatDateTime(
  value: string | number | Date,
  language?: AppLanguage,
): string {
  const date = value instanceof Date ? value : new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "—";
  }

  return new Intl.DateTimeFormat(getLocale(language), {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: TIME_ZONE,
  }).format(date);
}

export function formatDate(
  value: string | number | Date,
  language?: AppLanguage,
): string {
  const date = value instanceof Date ? value : new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "—";
  }

  return new Intl.DateTimeFormat(getLocale(language), {
    dateStyle: "medium",
    timeZone: TIME_ZONE,
  }).format(date);
}

export function formatTime(
  value: string | number | Date,
  language?: AppLanguage,
): string {
  const date = value instanceof Date ? value : new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "—";
  }

  return new Intl.DateTimeFormat(getLocale(language), {
    timeStyle: "short",
    timeZone: TIME_ZONE,
  }).format(date);
}
