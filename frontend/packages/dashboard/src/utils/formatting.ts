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

export function formatExactNumber(
  value: number,
  language?: AppLanguage,
): string {
  return new Intl.NumberFormat(getLocale(language), {
    maximumFractionDigits: 20,
  }).format(value);
}

export function formatDecimalNumber(
  value: number,
  fractionDigits = 1,
  language?: AppLanguage,
): string {
  return new Intl.NumberFormat(getLocale(language), {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }).format(value);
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

export function getTodayInIndia(): Date {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());

  const year = Number(parts.find((part) => part.type === "year")?.value);
  const month = Number(parts.find((part) => part.type === "month")?.value);
  const day = Number(parts.find((part) => part.type === "day")?.value);

  return new Date(Date.UTC(year, month - 1, day, 12));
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
