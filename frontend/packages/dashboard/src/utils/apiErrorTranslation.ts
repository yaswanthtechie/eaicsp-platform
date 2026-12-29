import type { TFunction } from "i18next";

interface ApiErrorDetails {
  name?: string;
  kind?: string;
  status?: number;
  message?: string;
  cause?: unknown;
}

export function translateApiError(
  error: unknown,
  t: TFunction,
  fallbackKey: string,
  unauthorizedKey = "common.apiErrors.unauthorized",
): string {
  let current: unknown = error;

  while (current instanceof Error) {

  const details = current as Error & ApiErrorDetails;

  if (details.kind === "unauthorized" || details.status === 401) {
    return t(unauthorizedKey);
  }

  if (details.kind === "unsupported") {
    return t("common.apiErrors.unsupported");
  }

  if (
    details.kind === "unavailable" ||
    (typeof details.status === "number" && details.status >= 500) ||
    /service.*unavailable|unavailable.*service/i.test(details.message ?? "")
  ) {
    return t("common.apiErrors.serviceUnavailable");
  }

  if (/timed out|too long|timeout/i.test(details.message ?? "")) {
    return t("common.apiErrors.timeout");
  }

  if (/invalid json|invalid format|contract|expected response/i.test(details.message ?? "")) {
    return t("common.apiErrors.invalidResponse");
  }

  if (typeof details.status === "number") {
    return t("common.apiErrors.requestFailed", { status: details.status });
  }

    current = details.cause;

  }

  return t(fallbackKey);
}

export function getApiErrorTranslation(
  error: unknown,
  t: TFunction,
  fallbackKey: string,
  unauthorizedKey = "common.apiErrors.unauthorized",
): string {
  return translateApiError(error, t, fallbackKey, unauthorizedKey);
}
